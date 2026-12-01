"""Search service: loads artifacts once at startup, then serves the single search path."""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import structlog

from visualseek_api.application.graph_view import GraphView
from visualseek_api.core.config import Settings

logger = structlog.get_logger(__name__)
WARMUP_QUERIES = ("chuột không dây", "Shimano", "thuốc giảm đau và tai nghe", "giày hàng hiệu")
# "Similar images" hides copies of the picture itself re-hosted on other pages.
SIMILAR_COPY = 0.97


def load_short_aliases(
    path: Path, graph: dict, review_fingerprint: str | None
) -> tuple[dict | None, str]:
    """The short-alias artifact, unless it was built against another graph or review."""
    if not path.exists():
        return None, "missing"
    data = json.loads(path.read_text(encoding="utf-8"))
    if (
        data.get("graph_fingerprint") != graph["fingerprint"]
        or data.get("corpus_fingerprint") != graph["corpus_fingerprint"]
        or data.get("identity_review_fingerprint") != review_fingerprint
    ):
        # A stale file could map a short name to a merged or rejected entity: skip it loudly.
        logger.warning("short_aliases_stale", path=str(path))
        return None, "stale"
    return data, "loaded"


def load_categories(path: Path, graph: dict) -> tuple[dict | None, str]:
    """The B2 category artifact, unless it was built for another corpus."""
    if not path.exists():
        return None, "missing"
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("corpus_fingerprint") != graph["corpus_fingerprint"]:
        logger.warning("categories_stale", path=str(path))
        return None, "stale"
    return data, "loaded"


@dataclass
class SearchService:
    pipeline: object
    image_paths: dict[str, str]
    image_root: Path
    info: dict
    graph_view: GraphView
    # asset_id -> {"description": text that was embedded, "page_url": source page}
    details: dict[str, dict]
    # asset_id -> graph entity ids of the image (doc_texts.jsonl), for the admin pages
    asset_entities: dict[str, list[str]] = field(default_factory=dict)
    categories: dict | None = None
    # Qdrant BM25 length normalisation of the collection (index_manifest.json)
    avg_doc_tokens: float = 0.0
    # Assets the identity review blocks; hidden images are added on top (application/admin.py).
    base_blocked: list[str] = field(default_factory=list)
    # asset_id -> file of an image uploaded in /admin
    upload_paths: dict[str, Path] = field(default_factory=dict)
    # One dedicated thread: CUDA work stays on a warmed thread (per-thread handles were
    # costing 20-30 ms on first use) and GPU access is serialised.
    executor: ThreadPoolExecutor = field(
        default_factory=lambda: ThreadPoolExecutor(max_workers=1, thread_name_prefix="search")
    )
    # Blocked assets as a set, refreshed per image search (admin replaces the review's list).
    _blocked: set[str] = field(default_factory=set, repr=False)
    # Image, similar and composed search settings, tunable at run time (/admin/settings).
    image_settings: object = None
    composed_settings: object = None
    similar_copy: float = SIMILAR_COPY

    @classmethod
    def load(cls, settings: Settings, reuse: SearchService | None = None) -> SearchService:
        """Load the artifacts. ``reuse`` (the running service) lends its encoders, Qdrant client
        and worker thread, so a reload after an admin release needs no second model copy."""
        from visualseek_retrieval.categories import load_descriptions
        from visualseek_retrieval.encoder import TextEncoder
        from visualseek_retrieval.entity_review import EntityReview
        from visualseek_retrieval.fusion import asset_payloads, load_visual
        from visualseek_retrieval.image_text import ImageTextEncoder
        from visualseek_retrieval.pipeline import SearchPipeline
        from visualseek_retrieval.qdrant_store import connect

        started = time.perf_counter()
        root = Path(settings.search_artifact_dir)
        # Both models come first, before the artifacts: mapping a checkpoint needs its size in
        # free Windows commit, and running out crashes the process (access violation in torch).
        old = reuse.pipeline if reuse else None
        encoder = old.encoder if old else TextEncoder(device=settings.search_embed_device)
        loaded_image_encoder = old.image_encoder if old else None
        if loaded_image_encoder is None and (root / "img_siglip2.npy").exists():
            loaded_image_encoder = ImageTextEncoder(device=settings.search_embed_device)
        graph = json.loads((root / "graph.json").read_text(encoding="utf-8"))
        entity_dense = np.load(root / "entity_dense.npy")
        index = json.loads((root / "index_manifest.json").read_text(encoding="utf-8"))
        if index["graph_fingerprint"] != graph["fingerprint"]:
            raise RuntimeError("Qdrant collection was built from a different graph snapshot")
        review_path = root / "identity_review.json"
        if not review_path.exists():
            packaged = Path(__file__).with_name("products-v1-identity-review.json")
            packaged_data = packaged.read_bytes()
            if json.loads(packaged_data)["corpus_fingerprint"] == graph["corpus_fingerprint"]:
                review_path = packaged
        review = (
            EntityReview.load(graph, review_path.read_bytes()) if review_path.exists() else None
        )
        short_aliases, short_status = load_short_aliases(
            root / "short_aliases.json", graph, review.fingerprint if review else None
        )
        tracked_categories = Path(__file__).resolve().parents[5] / "graph/entity_categories.json"
        cat_path = (
            tracked_categories if tracked_categories.exists() else root / "entity_categories.json"
        )
        categories, categories_status = load_categories(cat_path, graph)
        descriptions = (
            load_descriptions(cat_path.with_name("taxonomy-v1.json"), categories["taxonomy_sha256"])
            if categories
            else None
        )
        if categories and descriptions is None:
            logger.warning("category_descriptions_missing_or_stale")
        rows = [
            json.loads(line)
            for line in (root / "doc_texts.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        image_paths = {row["asset_id"]: row["image_path"] for row in rows}
        details = {
            row["asset_id"]: {"description": row.get("doc_text"), "page_url": row.get("page_url")}
            for row in rows
        }
        payloads = asset_payloads(rows, review, categories)
        image_encoder, fusion = load_visual(
            root,
            [row["asset_id"] for row in rows],
            settings.search_embed_device,
            encoder=loaded_image_encoder,
        )
        if old:
            client, transport = old.client, reuse.info["qdrant_transport"]
        else:
            client = connect(
                settings.qdrant_url,
                settings.qdrant_api_key,
                prefer_grpc=settings.qdrant_prefer_grpc,
            )
            transport = "grpc" if settings.qdrant_prefer_grpc else "rest"
        if settings.qdrant_prefer_grpc and not old:
            try:
                client.collection_exists(settings.search_collection)
            except Exception as error:  # port 6334 blocked, TLS interception, ...
                logger.warning("qdrant_grpc_unavailable_using_rest", error=str(error)[:200])
                client = connect(settings.qdrant_url, settings.qdrant_api_key)
                transport = "rest"
        pipeline = SearchPipeline(
            graph,
            entity_dense,
            encoder,
            client,
            settings.search_collection,
            review=review,
            short_aliases=short_aliases["aliases"] if short_aliases else None,
            suppressed_aliases=short_aliases["suppressed"]["aliases"] if short_aliases else None,
            categories=categories,
            category_descriptions=descriptions,
            image_encoder=image_encoder,
            fusion=fusion,
            payloads=payloads,
            asset_texts={row["asset_id"]: row.get("doc_text") or "" for row in rows},
        )
        executor = (
            reuse.executor
            if reuse
            else ThreadPoolExecutor(max_workers=1, thread_name_prefix="search")
        )
        for query in () if reuse else WARMUP_QUERIES:  # TLS, CUDA, tokenizer start-up
            try:
                executor.submit(pipeline.search, query).result()
            except Exception as error:  # a vector-store stall must not keep the API from starting
                logger.warning("warmup_query_failed", query=query, error=str(error)[:200])
        if not reuse and image_encoder is not None:
            # The image tower's first call sets up its CUDA kernels; pay it before the first user.
            from PIL import Image

            executor.submit(image_encoder.encode_images, [Image.new("RGB", (224, 224))]).result()
        image_root = (
            Path(settings.products_image_root)
            if settings.products_image_root
            else Path(
                json.loads((root.parent / "manifest.json").read_text(encoding="utf-8"))[
                    "image_root"
                ]
            )
        )
        info = {
            "collection": settings.search_collection,
            "points": index["points"],
            "graph_fingerprint": graph["fingerprint"],
            "aliases_sha256": graph.get("aliases_sha256"),
            "identity_review_fingerprint": pipeline.review.fingerprint,
            "short_aliases_fingerprint": short_aliases["fingerprint"] if short_aliases else None,
            "short_aliases_status": short_status,
            "categories_status": categories_status,
            "category_description_phrases": len(descriptions) if descriptions else 0,
            "categories_taxonomy_sha256": categories["taxonomy_sha256"] if categories else None,
            "corpus_fingerprint": graph["corpus_fingerprint"],
            "doc_texts_sha256": index["doc_texts_sha256"],
            "encoder_device": encoder.device,
            "qdrant_transport": transport,
            "settings": pipeline.settings.__dict__,
        }
        logger.info("search_loaded", seconds=round(time.perf_counter() - started, 1), **info)
        graph_view = GraphView(graph, categories, pipeline.review)
        return cls(
            pipeline,
            image_paths,
            image_root,
            info,
            graph_view,
            details,
            executor=executor,
            asset_entities={row["asset_id"]: row["entity_ids"] for row in rows},
            categories=categories,
            avg_doc_tokens=float(index.get("avg_doc_tokens") or 0.0),
            base_blocked=list(pipeline.review.blocked_assets),
        )

    def search(self, query: str, brand_id: str | None = None, branch_scores: bool = False) -> dict:
        return self.pipeline.search(
            query, brand_id=brand_id, with_similarity=True, with_branch_scores=branch_scores
        )

    def search_drugs(
        self,
        query: str,
        section: str,
        groups: list[str] | None = None,
        forms: list[str] | None = None,
    ) -> dict:
        """One section of the drug catalogue as product cards. Run it on ``executor``."""
        from visualseek_retrieval.condition import audiences
        from visualseek_retrieval.drug_search import drug_cards, drug_scope, infer_query_filters

        labels = self.categories["entities"]
        q_groups, q_forms, q_pred, pure_form = infer_query_filters(query)
        eff_groups = (
            list(set(groups) & set(q_groups))
            if (groups and q_groups)
            else (groups or q_groups or None)
        )
        eff_forms = (
            list(set(forms) & set(q_forms)) if (forms and q_forms) else (forms or q_forms or None)
        )
        scope = (
            drug_scope(labels, section, eff_groups, eff_forms, predicate=q_pred)
            & self.pipeline.entities.keys()
        )
        if not scope and (q_groups or q_forms) and not (groups or forms):
            # The inferred form has no product: search the whole section rather than answer nothing.
            scope = drug_scope(labels, section, groups, forms) & self.pipeline.entities.keys()
            pure_form = False
        result = self.pipeline.search(query, scope=scope)
        if pure_form and result.get("out_of_scope") and scope:
            # Pure group/form queries ("thuốc đông y dạng siro") are valid in-scope browse queries;
            # rank all products in the narrowed scope directly if the OOS gate tripped.
            prev_oos = self.pipeline.settings.out_of_scope_max
            try:
                self.pipeline.settings.out_of_scope_max = 0.0
                result = self.pipeline.search(query, scope=scope)
            finally:
                self.pipeline.settings.out_of_scope_max = prev_oos
        cards = drug_cards(self.pipeline, result, labels, scope, pure_form=pure_form)
        asked = audiences(query)
        self._flag_cautions(cards, asked)
        return {**result, "cards": cards, "audience": asked}

    def _flag_cautions(self, cards: list[dict], audience: list[str]) -> None:
        """``card["cautions"]``: why a drug is set apart for the people the query names."""
        from visualseek_retrieval.cautions import box_text, caution_table

        wanted = {card["entity_id"] for card in cards} if audience else set()
        texts: dict[str, list[str]] = {entity_id: [] for entity_id in wanted}
        if wanted:
            review = self.pipeline.review
            blocked = set(review.blocked_assets)
            # Every picture of a product, not only those on its card: any may show the box
            # that names the ingredient.
            for asset_id, entity_ids in self.asset_entities.items():
                if asset_id in blocked:
                    continue
                shown = wanted.intersection(review.result_ids(asset_id, entity_ids))
                if shown:
                    text = box_text((self.details.get(asset_id) or {}).get("description"))
                    for entity_id in shown:
                        texts[entity_id].append(text)
        for card in cards:
            parts = [
                card["name"],
                *(value["label"] for value in card["ingredients"]),
                *texts.get(card["entity_id"], ()),
            ]
            card["cautions"] = caution_table().flags(parts, audience)

    def drug_facets(self) -> dict:
        from visualseek_retrieval.drug_search import drug_facets

        return drug_facets(self.pipeline, self.categories["entities"])

    def search_drug_image(
        self,
        image,
        section: str,
        groups: list[str] | None = None,
        forms: list[str] | None = None,
    ) -> dict:
        """The medicines (or supplements) that look like a photo. Run it on ``executor``."""
        from visualseek_retrieval.drug_search import (
            OTHER_SECTION_MARGIN,
            SECTIONS,
            drug_image_cards,
            drug_scope,
            rank_drug_images,
        )

        pipeline = self.pipeline
        labels = self.categories["entities"]
        tick = time.perf_counter()
        vector = pipeline.image_encoder.encode_images([image])[0]
        embedded = time.perf_counter()
        blocked = frozenset(pipeline.review.blocked_assets)
        asset_ids = pipeline.fusion.asset_ids
        # Read once: both sections are ranked from it.
        shown = {asset_id: self._entities_of(asset_id, blocked) for asset_id in asset_ids}

        def rank(scope: frozenset[str]):
            return rank_drug_images(
                pipeline.fusion.img,
                asset_ids,
                vector,
                shown.__getitem__,
                scope & pipeline.entities.keys(),
            )

        ranking, product = rank(drug_scope(labels, section, groups, forms))
        cards = drug_image_cards(pipeline, ranking, product, labels)
        # A photo of a supplement searched among medicines would only find lookalikes: say so.
        [other] = SECTIONS.keys() - {section}
        other_ranking, _ = rank(drug_scope(labels, other))
        closer = None
        if other_ranking.products:
            best = other_ranking.products[0]
            if best.best_cosine > (ranking.best_cosine or 0.0) + OTHER_SECTION_MARGIN:
                closer = {
                    "section": other,
                    "name": pipeline.entities[best.entity_id]["name"],
                    "best_cosine": best.best_cosine,
                }
        return {
            "cards": cards,
            "confident": ranking.confident,
            "best_cosine": ranking.best_cosine,
            "weak_match": ranking.weak,
            "other_section": closer,
            "timings": {
                "embed_image": round((embedded - tick) * 1000, 2),
                "rank": round((time.perf_counter() - embedded) * 1000, 2),
            },
        }

    @property
    def image_search_ready(self) -> bool:
        pipeline = self.pipeline
        return pipeline.fusion is not None and pipeline.image_encoder is not None

    def search_image(self, image) -> dict:
        """Search with a decoded PIL image. Run it on ``executor``: the GPU and the in-memory
        image matrix (``VisualFusion.extend``) are only touched from that thread."""
        tick = time.perf_counter()
        vector = self.pipeline.image_encoder.encode_images([image])[0]
        embed_ms = (time.perf_counter() - tick) * 1000
        result = self._rank_image(vector)
        result["timings"]["embed_image"] = round(embed_ms, 2)
        return result

    def search_similar(self, asset_id: str) -> dict | None:
        """Images like one of the collection, from its stored vector (no model call); None for
        an image that is not searchable. Run it on ``executor``."""
        fusion = self.pipeline.fusion
        row = fusion.row.get(asset_id)
        blocked = frozenset(self.pipeline.review.blocked_assets)
        if row is None or not self._entities_of(asset_id, blocked):
            return None
        return self._rank_image(fusion.img[row], exclude=(asset_id,), hide_above=self.similar_copy)

    def _rank_image(self, vector, exclude=(), hide_above: float | None = None) -> dict:
        from visualseek_retrieval.image_search import rank_images

        pipeline = self.pipeline
        blocked = frozenset(pipeline.review.blocked_assets)
        tick = time.perf_counter()
        ranking = rank_images(
            pipeline.fusion.img,
            pipeline.fusion.asset_ids,
            vector,
            lambda asset_id: self._entities_of(asset_id, blocked),
            settings=self.image_settings,
            exclude=exclude,
            hide_above=hide_above,
        )
        rank_ms = (time.perf_counter() - tick) * 1000
        return {
            "results": [
                self._image_hit(asset_id, score=cosine, img=cosine)
                for asset_id, cosine in ranking.hits
            ],
            "products": [product.__dict__ for product in ranking.products],
            "confident": ranking.confident,
            "margin": ranking.margin,
            "best_cosine": ranking.best_cosine,
            "weak_match": ranking.weak,
            "timings": {"rank": round(rank_ms, 2)},
        }

    def _image_hit(
        self, asset_id: str, *, score: float, img: float, graph: float | None = None
    ) -> dict:
        """A result of a search that ranked the in-memory image matrix. ``img`` is the cosine
        to the query picture, ``score`` what the page is ordered by."""
        from visualseek_retrieval.pipeline import _public

        payload = self.pipeline.payloads.get(asset_id) or {}
        return {
            "asset_id": asset_id,
            "score": score,
            "scores": {
                **dict.fromkeys(("dense", "sparse", "graph_prefetch", "category")),
                "graph": graph,
                "img": img,
                "rrf": score,
            },
            **_public(payload),
            # an admin upload may carry None for these
            "categories": payload.get("categories") or [],
            "market_tiers": payload.get("market_tiers") or [],
            "entity_ids": self.pipeline.review.result_ids(
                asset_id, payload.get("entity_ids") or []
            ),
        }

    def search_composed(self, image, query: str) -> dict:
        """Search with a decoded PIL image and words about it. Run it on ``executor``."""
        from visualseek_retrieval.composed_search import (
            TextIntent,
            channel_scores,
            rank_composed,
        )
        from visualseek_retrieval.image_search import ImageSearchSettings

        pipeline = self.pipeline
        timings: dict[str, float] = {}

        def timed(stage: str, run):
            tick = time.perf_counter()
            value = run()
            timings[stage] = round((time.perf_counter() - tick) * 1000, 2)
            return value

        image_vector = timed(
            "embed_image", lambda: pipeline.image_encoder.encode_images([image])[0]
        )
        doc_vector = timed("embed_query", lambda: pipeline.encoder.encode([query])[0])
        clip_vector = timed("embed_text_image", lambda: pipeline.image_encoder.encode([query])[0])
        plan = timed(
            "understand", lambda: pipeline.plan(query, pipeline.spotter.spot(query, doc_vector))
        )
        intent = TextIntent.from_plan(plan, pipeline.review.canonical)
        fusion = pipeline.fusion
        blocked = frozenset(pipeline.review.blocked_assets)

        def rank():
            scores = channel_scores(fusion, image_vector, clip_vector, doc_vector)
            ranking = rank_composed(
                scores,
                fusion.asset_ids,
                lambda asset_id: self._entities_of(asset_id, blocked),
                self._rows_showing,
                intent,
                settings=self.composed_settings,
                grouping=self.image_settings,
            )
            return scores, ranking

        scores, ranking = timed("rank", rank)
        hits = []
        for asset_id, fused in ranking.hits:
            row = fusion.row[asset_id]
            cosine = round(float(scores.image[row]), 4)
            hit = self._image_hit(asset_id, score=fused, img=cosine)
            hit["similarity"] = {
                "text": round(float(scores.doc[row]), 4),
                "image": round(float(scores.clip[row]), 4),
            }
            hit["named"] = bool(intent.targets.intersection(hit["entity_ids"]))
            hits.append(hit)
        # A product's cosine is that of the picture shown for it, not its fused score.
        products = [
            {
                **product.__dict__,
                "best_cosine": round(float(scores.image[fusion.row[product.asset_id]]), 4),
            }
            for product in ranking.products
        ]
        best = max((hit["scores"]["img"] for hit in hits), default=None)
        weak_threshold = (
            self.image_settings.weak_match
            if self.image_settings is not None
            else ImageSearchSettings().weak_match
        )
        return {
            "query": query,
            "results": hits,
            "products": products,
            "confident": ranking.confident,
            "margin": ranking.margin,
            "best_cosine": best,
            "weak_match": best is None or best < weak_threshold,
            "named": self._named_by(plan) if intent.targets else [],
            "named_products": len(intent.targets),
            "excluded_products": len(intent.excluded),
            "without": plan.without,
            "timings": timings,
        }

    def _named_by(self, plan) -> list[dict]:
        """What the words of a composed search point at: products, brands, graph values."""
        pipeline = self.pipeline
        named = [{"id": e, "label": pipeline.entities[e]["name"]} for e in plan.seeds]
        for value_id in plan.value_ids:
            if value_id in pipeline.brands:
                named.append({"id": value_id, "label": pipeline.brands[value_id]["name"]})
            elif node := pipeline.enrichment.nodes.get(value_id):
                named.append({"id": value_id, "label": node["label"]})
        return named

    def _rows_showing(self, wanted: frozenset[str]) -> np.ndarray:
        """Boolean mask of the image rows that show any of ``wanted`` (canonical ids)."""
        review = self.pipeline.review
        payloads = self.pipeline.payloads
        # Payload ids are corpus ids: an entity merged by SAME_AS appears under its members.
        raw = set(review.indexed_ids(sorted(wanted)))
        asset_ids = self.pipeline.fusion.asset_ids
        mask = np.zeros(len(asset_ids), dtype=bool)
        for row, asset_id in enumerate(asset_ids):
            entity_ids = (payloads.get(asset_id) or {}).get("entity_ids") or []
            if not raw.isdisjoint(entity_ids):
                mask[row] = bool(wanted.intersection(review.result_ids(asset_id, entity_ids)))
        return mask

    def _entities_of(
        self, asset_id: str, blocked: frozenset[str] | set[str] | None = None
    ) -> list[str]:
        """The products an image shows; none for an image that must not be shown (blocked by
        the review or hidden in admin, a deleted upload, no product left)."""
        active_blocked = (
            blocked if blocked is not None else frozenset(self.pipeline.review.blocked_assets)
        )
        if asset_id in active_blocked:
            return []
        payload = self.pipeline.payloads.get(asset_id)
        if payload is None:
            return []
        return self.pipeline.review.result_ids(asset_id, payload.get("entity_ids") or [])

    def _product_of(
        self, asset_id: str, blocked: frozenset[str] | set[str] | None = None
    ) -> str | None:
        """The first product an image is grouped under (kept for compatibility)."""
        return min(self._entities_of(asset_id, blocked), default=None)

    def image_file(self, asset_id: str) -> Path | None:
        uploaded = self.upload_paths.get(asset_id)
        if uploaded is not None:
            return uploaded if uploaded.exists() else None
        relative = self.image_paths.get(asset_id)
        if relative is None:
            return None
        path = (self.image_root / relative).resolve()
        return path if path.is_relative_to(self.image_root.resolve()) and path.exists() else None
