"""graph-v1: the text search measured on its own domain, graph relations between products.

Origin, brand, use, ingredient and vehicle fit. Every query is run twice:

  graph  the text flow the API serves
  plain  the same corpus and text encoder without the graph: bge-m3 + keywords (RRF)

``build`` samples products and relation values from the graph with a fixed seed and writes every
phrasing of each, with its answer key. It never runs a search. The phrasings below were written
before the pipeline's cue lists were read. ``run`` scores the frozen file.

One revision after the first run (2026-12-01), for two wrong answer keys, not for any score:
use and ingredient values are asked as "thuốc ..." only when every product of the value is a
medicine, and "đặc sản cùng vùng" is asked of foods only, with food answers. No phrasing was
added or reworded. The first results are kept beside the run as run-v0-flawed-keys.json.

Answer keys come from the graph's own edges, so the numbers say whether the flow answers what the
graph holds, NOT whether the graph is right. ``edges`` reports how much of the graph is reviewed
or written in the product's own text, and writes a sample for a person to judge.

Unit: products among the first 10 images. P = share of shown products in the key; R@10 = found /
min(10, key); Hit@1; leak = the product the query starts from is shown among "others". The
``lookup`` families ask for a value of one product ("X xuất xứ ở đâu"): the key is that product,
and ``value_shown`` says whether the response names the value.

The text encoder runs on the CPU (query vectors cached beside --out), so the API may stay up.
Image fusion is off: relation queries never use it. Read only. Latency is not measured.

  python scripts/bench_graph.py build
  python scripts/bench_graph.py edges
  python scripts/bench_graph.py run --out <run.json> [--qdrant-url http://127.0.0.1:6333]
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
for extra in ("scripts", "packages/retrieval/src", "services/api/src"):
    sys.path.insert(0, str(ROOT / extra))

from visualseek_retrieval.text import normalize  # noqa: E402

SET = ROOT / "eval/graph-v1"
SEED = 2026120101
K = 10
ITEMS = 25  # sampled products or values per family
PLAIN_DEPTH = 30
SPECIALTY_SAME = "đặc sản cùng vùng"

# family: (relation, kind, phrasings). {v} value, {x} product, {n} a phrasing without accents.
FAMILIES: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "O1_origin_specialty": ("ORIGIN", "value", (
        "đặc sản {v}", "{v} có đặc sản gì", "đặc sản xuất xứ từ {v}", "{n}đặc sản {v}")),
    "O2_origin_place": ("ORIGIN", "value", (
        "sản phẩm xuất xứ từ {v}", "sản phẩm có nguồn gốc từ {v}", "sản phẩm xuất sứ {v}",
        "{n}sản phẩm xuất xứ {v}")),
    "O3_origin_country": ("ORIGIN", "value", (
        "sản phẩm xuất xứ từ {v}", "hàng có xuất xứ {v}", "sản phẩm xuất sứ {v}",
        "{n}sản phẩm xuất xứ {v}")),
    "O4_origin_same_region": ("ORIGIN", "same", (
        "sản phẩm cùng xuất xứ với {x}", "đặc sản cùng vùng với {x}",
        "sản phẩm khác cùng nguồn gốc với {x}", "{n}sản phẩm cùng xuất xứ với {x}")),
    "O5_origin_same_country": ("ORIGIN", "same", (
        "sản phẩm cùng xuất xứ với {x}", "sản phẩm khác cùng nước sản xuất với {x}",
        "{n}sản phẩm cùng xuất xứ với {x}")),
    "O6_origin_lookup": ("ORIGIN", "lookup", (
        "{x} xuất xứ ở đâu", "nguồn gốc của {x}", "{x} xuất sứ nước nào")),
    "B1_brand_products": ("MADE_BY", "value", (
        "sản phẩm của hãng {v}", "{v} có những sản phẩm gì", "hàng thương hiệu {v}",
        "{n}sản phẩm của hãng {v}")),
    "B2_brand_siblings": ("MADE_BY", "same", (
        "sản phẩm khác cùng hãng với {x}", "sản phẩm khác của hãng làm {x}",
        "hãng sản xuất {x} còn bán gì", "{n}sản phẩm khác cùng hãng với {x}")),
    "B3_brand_lookup": ("MADE_BY", "lookup", (
        "{x} là của hãng nào", "thương hiệu của {x}", "hãng sản xuất {x}")),
    "T1_use_value": ("TREATS", "value", (
        "thuốc trị {v}", "thuốc dùng cho {v}", "sản phẩm có công dụng {v}")),
    "T2_use_same": ("TREATS", "same", (
        "thuốc cùng công dụng với {x}", "thuốc khác chữa cùng bệnh với {x}",
        "{n}thuốc cùng công dụng với {x}")),
    "I1_ingredient_value": ("HAS_INGREDIENT", "value", (
        "thuốc chứa {v}", "sản phẩm có thành phần {v}", "thuốc có hoạt chất {v}")),
    "I2_ingredient_same": ("HAS_INGREDIENT", "same", (
        "thuốc cùng hoạt chất với {x}", "sản phẩm cùng thành phần với {x}",
        "{n}thuốc cùng hoạt chất với {x}")),
    "F1_fits_value": ("FITS", "value", (
        "phụ tùng lắp cho {v}", "phụ kiện dùng cho {v}", "đồ lắp được cho xe {v}")),
    "F2_fits_same": ("FITS", "same", (
        "phụ tùng lắp được cho cùng dòng xe với {x}", "phụ kiện cùng dòng xe tương thích với {x}",
        "{n}phụ tùng lắp được cho cùng dòng xe với {x}")),
}  # fmt: skip
SECTIONS = {"O": "origin", "B": "brand", "T": "use", "I": "ingredient", "F": "fits"}
EDGE_RELATIONS = ("ORIGIN", "MADE_BY", "TREATS", "HAS_INGREDIENT", "FITS")


def jsonl(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


# ---- the service, without a GPU --------------------------------------------------------------
class CachedEncoder:
    """bge-m3 on the CPU in half precision, loaded only for a text not in the cache."""

    device = "cpu"

    def __init__(self, path: Path | None) -> None:
        self.path, self.model, self.cache = path, None, {}
        if path and path.exists():
            saved = np.load(path, allow_pickle=False)
            self.cache = dict(zip(saved["texts"].tolist(), saved["vectors"], strict=True))

    def _load(self):
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        os.environ.setdefault("USE_TF", "0")
        import torch
        from sentence_transformers import SentenceTransformer

        from visualseek_retrieval.encoder import MODEL_ID, MODEL_REVISION, QUERY_MAX_TOKENS

        model = SentenceTransformer(
            MODEL_ID, revision=MODEL_REVISION, device="cpu",
            model_kwargs={"torch_dtype": torch.float16},
        )  # fmt: skip
        model.max_seq_length = QUERY_MAX_TOKENS
        return model

    def encode(self, texts: list[str], batch_size: int = 32) -> np.ndarray:
        missing = list(dict.fromkeys(t for t in texts if t not in self.cache))
        if missing:
            self.model = self.model or self._load()
            vectors = self.model.encode(
                missing, batch_size=batch_size, normalize_embeddings=True,
                convert_to_numpy=True, show_progress_bar=False,
            ).astype(np.float32)  # fmt: skip
            self.cache.update(zip(missing, vectors, strict=True))
        return np.stack([self.cache[t] for t in texts])

    def save(self) -> None:
        if self.path and self.cache:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            np.savez(
                self.path,
                texts=np.array(list(self.cache)),
                vectors=np.stack(list(self.cache.values())),
            )


def load_service(encoder: CachedEncoder, qdrant_url: str | None, images: bool = False):
    """The service as the API builds it, with the CPU encoder. The image model (visual fusion
    of descriptive queries) is loaded only with ``images``: relation queries never use it."""
    if qdrant_url:
        os.environ["QDRANT_URL"] = qdrant_url
        os.environ["QDRANT_PREFER_GRPC"] = "false"
        if "127.0.0.1:6333" in qdrant_url:
            os.environ["QDRANT_API_KEY"] = ""
    os.environ["SEARCH_EMBED_DEVICE"] = "cpu"

    import benchmark_modes

    from visualseek_api.application import search as search_module
    from visualseek_retrieval import encoder as encoder_module
    from visualseek_retrieval import image_text

    class NoImageModel:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def encode_images(self, images):
            return None

    encoder_module.TextEncoder = lambda *args, **kwargs: encoder
    if not images:
        image_text.ImageTextEncoder = NoImageModel
    search_module.WARMUP_QUERIES = ()
    service = benchmark_modes.load_service()
    if not images:
        service.pipeline.image_encoder = None
    return service


# ---- the graph as an answer key --------------------------------------------------------------
class Graph:
    def __init__(self, service) -> None:
        pipeline = self.pipeline = service.pipeline
        self.canonical = pipeline.review.canonical
        blocked = set(pipeline.review.blocked_assets)
        self.assets: dict[str, set[str]] = defaultdict(set)
        for asset_id, payload in pipeline.payloads.items():
            if asset_id not in blocked:
                for entity_id in pipeline.review.result_ids(asset_id, payload["entity_ids"]):
                    self.assets[entity_id].add(asset_id)
        self.known = {e for e in self.assets if e in pipeline.entities}
        # value -> products and product -> values, per relation, on canonical ids
        self.products: dict[str, dict[str, set[str]]] = {
            r: defaultdict(set) for r in EDGE_RELATIONS
        }
        self.values: dict[str, dict[str, set[str]]] = {r: defaultdict(set) for r in EDGE_RELATIONS}
        for brand_id, entity_ids in pipeline.by_brand.items():
            for entity_id in entity_ids:
                self._add("MADE_BY", entity_id, brand_id)
        for (rel, node_id), entity_ids in list(pipeline.enrichment.by_node.items()):
            if rel in self.products:
                for entity_id in entity_ids:
                    self._add(rel, entity_id, node_id)
        names = defaultdict(set)
        for entity_id in self.known:
            names[normalize(self.core(entity_id))].add(entity_id)
        # A query may only name a product whose name points at nothing else.
        self.unique = {
            next(iter(ids)) for name, ids in names.items() if len(ids) == 1 and len(name) >= 4
        }

    def _add(self, rel: str, entity_id: str, value_id: str) -> None:
        entity_id = self.canonical(entity_id)
        if entity_id in self.known:
            self.products[rel][value_id].add(entity_id)
            self.values[rel][entity_id].add(value_id)

    def core(self, entity_id: str) -> str:
        entity = self.pipeline.entities[entity_id]
        return (entity.get("core") or entity["name"]).strip()

    def label(self, rel: str, value_id: str) -> str:
        if rel == "MADE_BY":
            return self.pipeline.brands[value_id]["name"]
        return self.pipeline.enrichment.nodes[value_id]["label"]

    def l1(self, entity_id: str) -> str | None:
        return self.pipeline._entity_l1(entity_id)


# ---- build -----------------------------------------------------------------------------------
def candidates(graph: Graph, family: str) -> list[dict]:
    """Every item a family could ask about, each with its answer key."""
    from visualseek_retrieval.enrichment import is_vietnamese_place, place_scope

    rel, kind, _ = FAMILIES[family]
    products, values = graph.products[rel], graph.values[rel]
    out = []
    if kind == "value":
        for value_id, members in sorted(products.items()):
            if (
                value_id not in graph.pipeline.brands
                and value_id not in graph.pipeline.enrichment.nodes
            ):
                continue
            label = graph.label(rel, value_id)
            key = set(members)
            if family == "O1_origin_specialty":
                key = {e for e in key if graph.l1(e) == "food"}
                if not is_vietnamese_place(label):
                    continue
            elif family == "O2_origin_place" and not is_vietnamese_place(label):
                continue
            elif family == "O3_origin_country" and place_scope(label) != "country":
                continue
            elif family.startswith(("T1", "I1")) and not all(
                str(graph.l1(e)).startswith("drug") for e in key
            ):
                # "thuốc trị <value>" is only a sensible question when medicines carry it:
                # uses and ingredients of food or tools are in the same relations.
                continue
            minimum = 3 if family == "O3_origin_country" else 2
            if len(key) >= minimum and len(label) >= 2:
                out.append({"item": value_id, "slot": {"v": label}, "key": key, "value": value_id})
        return out
    for entity_id in sorted(graph.unique):
        mine = values.get(entity_id)
        if not mine:
            continue
        if family.startswith(("O4", "O5")):
            scope = "region" if family.startswith("O4") else "country"
            mine = {v for v in mine if place_scope(graph.label(rel, v)) == scope}
        if not mine:
            continue
        if kind == "lookup":
            out.append({"item": entity_id, "slot": {"x": graph.core(entity_id)},
                        "key": {entity_id}, "values": sorted(mine)})  # fmt: skip
            continue
        others = set().union(*(products[v] for v in mine)) - {entity_id}
        if family.startswith(("T2", "I2")) and not str(graph.l1(entity_id)).startswith("drug"):
            continue
        if others:
            out.append({"item": entity_id, "slot": {"x": graph.core(entity_id)}, "key": others,
                        "leak": entity_id, "anchor_l1": graph.l1(entity_id)})  # fmt: skip
    return out


def phrase(template: str, slot: dict) -> str:
    if template.startswith("{n}"):
        return normalize(template[3:].format(**slot))
    return template.format(**slot)


def build(args: argparse.Namespace) -> None:
    service = load_service(CachedEncoder(None), args.qdrant_url)
    graph = Graph(service)
    rows, pools = [], {}
    for family, (rel, kind, templates) in FAMILIES.items():
        pool = candidates(graph, family)
        pools[family] = len(pool)
        rng = random.Random(f"{SEED}:{family}")
        rng.shuffle(pool)
        for number, item in enumerate(pool[:ITEMS]):
            for variant, template in enumerate(templates):
                row = {
                    "id": f"{family[:2]}-{number:02d}-{variant}",
                    "family": family,
                    "relation": rel,
                    "kind": kind,
                    "item": item["item"],
                    "variant": variant,
                    "template": template,
                    "query": phrase(template, item["slot"]),
                    "key": sorted(item["key"]),
                }
                for extra in ("leak", "value", "values", "anchor_l1"):
                    if extra in item:
                        row[extra] = item[extra]
                if "leak" in item:
                    row["key_same_l1"] = sorted(
                        e for e in item["key"] if graph.l1(e) == item["anchor_l1"]
                    )
                if template.startswith(SPECIALTY_SAME):
                    # "đặc sản" asks for food, as in O1: only for a food and only food answers.
                    food = sorted(e for e in item["key"] if graph.l1(e) == "food")
                    if item["anchor_l1"] != "food" or not food:
                        continue
                    row["key"] = row["key_same_l1"] = food
                rows.append(row)
    SET.mkdir(parents=True, exist_ok=True)
    body = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    (SET / "queries.jsonl").write_text(body, encoding="utf-8", newline="\n")
    manifest = {
        "built": time.strftime("%Y-%m-%d %H:%M"),
        "seed": SEED,
        "queries": len(rows),
        "items_by_family": {f: min(ITEMS, n) for f, n in pools.items()},
        "candidates_by_family": pools,
        "graph_fingerprint": service.pipeline.graph["fingerprint"],
        "sha256": hashlib.sha256(body.encode()).hexdigest(),
        "search_run_while_building": False,
    }
    (SET / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=1))


# ---- edge quality ----------------------------------------------------------------------------
def written_in_text(graph: Graph, entity_id: str, label: str, texts: dict[str, list[str]]) -> bool:
    wanted = f" {normalize(label)} "
    parts = [graph.pipeline.entities[entity_id]["name"], *texts.get(entity_id, ())]
    return any(wanted in f" {normalize(part)} " for part in parts)


def edges(args: argparse.Namespace) -> None:
    service = load_service(CachedEncoder(None), args.qdrant_url)
    graph = Graph(service)
    pipeline = graph.pipeline
    texts: dict[str, list[str]] = defaultdict(list)
    pages: dict[str, str] = {}
    for entity_id, assets in graph.assets.items():
        for asset_id in sorted(assets):
            detail = service.details.get(asset_id) or {}
            texts[entity_id].append(detail.get("description") or "")
            if detail.get("page_url"):
                pages.setdefault(entity_id, detail["page_url"])
    report, sample = {}, []
    for rel in EDGE_RELATIONS:
        pairs = sorted((e, v) for e, vs in graph.values[rel].items() for v in vs)
        reviewed = []
        for entity_id, value_id in pairs:
            if rel == "MADE_BY":
                edge = pipeline.brand_edges.get((entity_id, value_id), {})
            else:
                edge = pipeline.enrichment.edges.get((rel, entity_id, value_id), {})
            reviewed.append(bool(edge.get("reviewed")))
        stated = [written_in_text(graph, e, graph.label(rel, v), texts) for e, v in pairs]
        sizes = [len(p) for p in graph.products[rel].values()]
        report[rel] = {
            "edges": len(pairs),
            "products": len(graph.values[rel]),
            "values": len(sizes),
            "values_with_one_product": sum(s == 1 for s in sizes),
            "reviewed_share": round(float(np.mean(reviewed)), 3) if pairs else None,
            "value_written_in_product_text_share": round(float(np.mean(stated)), 3)
            if pairs
            else None,
        }
        if rel == "ORIGIN":
            chosen = random.Random(SEED).sample(range(len(pairs)), min(60, len(pairs)))
            for index in chosen:
                entity_id, value_id = pairs[index]
                sample.append({
                    "product": pipeline.entities[entity_id]["name"],
                    "origin_in_graph": graph.label(rel, value_id),
                    "written_in_text": "yes" if stated[index] else "no",
                    "human_reviewed": "yes" if reviewed[index] else "no",
                    "page_url": pages.get(entity_id, ""),
                    "verdict (right/wrong/unsure)": "",
                })  # fmt: skip
    SET.mkdir(parents=True, exist_ok=True)
    (SET / "edge-quality.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), "utf-8"
    )
    sheet = SET / "origin-edge-sample.csv"
    if not sheet.exists():  # never overwrite verdicts
        with sheet.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(sample[0]))
            writer.writeheader()
            writer.writerows(sample)
    print(json.dumps(report, ensure_ascii=False, indent=1))


# ---- run -------------------------------------------------------------------------------------
def score(row: dict, shown: list[str]) -> dict:
    """Metrics of the products shown for one query, in the order shown."""
    key, top = set(row["key"]), shown[:K]
    ok = [e in key for e in top]
    out = {
        "answered": float(bool(top)),
        "p": sum(ok) / len(top) if top else 0.0,
        "r10": sum(ok) / min(K, len(key)),
        "hit1": float(bool(ok) and ok[0]),
        "hit10": float(any(ok)),
    }
    if "leak" in row:
        out["leak"] = float(row["leak"] in top)
    if row.get("key_same_l1"):
        same = set(row["key_same_l1"])
        out["r10_same_category"] = sum(e in same for e in top) / min(K, len(same))
    return out


def shown_products(hits: list[tuple[str, list[str]]]) -> list[str]:
    return list(dict.fromkeys(e for _, entity_ids in hits[:K] for e in entity_ids))


def plain_search(pipeline, query: str) -> list[tuple[str, list[str]]]:
    """bge-m3 + keywords, no spotting, no expansion, no graph filter or boost."""
    from visualseek_retrieval import lexical
    from visualseek_retrieval.pipeline import _sort_tied_points
    from visualseek_retrieval.qdrant_store import RANK_PAYLOAD, EntityBoosts, build_request

    vector = pipeline.encoder.encode([query])[0]
    request = build_request(
        vector.tolist(), lexical.query_vector(query), EntityBoosts(),
        depth=pipeline.settings.depth, blocked_assets=pipeline.review.blocked_assets,
    )  # fmt: skip
    result = pipeline.client.query_points(
        pipeline.collection, limit=PLAIN_DEPTH, with_payload=RANK_PAYLOAD, **request
    )
    out = []
    for point in _sort_tied_points(result.points, pipeline._doc_tie_scorer(vector)):
        asset_id = point.payload["asset_id"]
        entity_ids = pipeline.review.result_ids(asset_id, point.payload["entity_ids"])
        if entity_ids:
            out.append((asset_id, entity_ids))
    return out


def clustered_ci(per_item: list[float], seed: int = 0, rounds: int = 4000) -> list[float]:
    """95 % bootstrap interval of the mean over items; the phrasings of an item stay together."""
    data = np.asarray(per_item, dtype=float)
    rng = np.random.default_rng(seed)
    means = data[rng.integers(0, len(data), (rounds, len(data)))].mean(axis=1)
    return [round(float(np.percentile(means, q)), 3) for q in (2.5, 97.5)]


def aggregate(rows: list[dict], mode: str) -> dict:
    keys = sorted({k for r in rows for k in r[mode]["score"]})
    out: dict = {"queries": len(rows), "items": len({(r["family"], r["item"]) for r in rows})}
    for key in keys:
        values = [r[mode]["score"][key] for r in rows if key in r[mode]["score"]]
        out[key] = round(float(np.mean(values)), 3)
    return out


def compare(rows: list[dict], key: str) -> dict:
    items = defaultdict(list)
    for r in rows:
        items[r["family"], r["item"]].append(r["graph"]["score"][key] - r["plain"]["score"][key])
    per_item = [float(np.mean(v)) for v in items.values()]
    return {"delta": round(float(np.mean(per_item)), 3), "ci95": clustered_ci(per_item)}


def summarise(rows: list[dict]) -> dict:
    relation_rows = [r for r in rows if r["kind"] != "lookup"]
    groups = {"all_relation_queries": relation_rows}
    for letter, name in SECTIONS.items():
        groups[f"section:{name}"] = [r for r in relation_rows if r["family"][0] == letter]
    for family in FAMILIES:
        groups[family] = [r for r in rows if r["family"] == family]
    out = {}
    for name, mine in groups.items():
        if not mine:
            continue
        entry = {mode: aggregate(mine, mode) for mode in ("graph", "plain")}
        entry["graph_minus_plain"] = {k: compare(mine, k) for k in ("p", "r10", "hit1")}
        items = defaultdict(list)
        for r in mine:
            items[r["family"], r["item"]].append(r["graph"]["score"]["r10"])
        entry["graph_r10_ci95"] = clustered_ci([float(np.mean(v)) for v in items.values()])
        relation = [r["graph"]["right_relation"] for r in mine]
        entry["right_relation_share"] = round(float(np.mean(relation)), 3)
        if mine[0]["kind"] == "lookup":
            for key in ("value_shown", "all_values_shown", "answered_other_product"):
                entry[f"{key}_share"] = round(float(np.mean([r["graph"][key] for r in mine])), 3)
        out[name] = entry
    return out


def by_phrasing(rows: list[dict]) -> list[dict]:
    grouped = defaultdict(list)
    for r in rows:
        grouped[r["family"], r["template"]].append(r)
    return [
        {
            "family": family,
            "template": template,
            "n": len(mine),
            "r10": round(float(np.mean([r["graph"]["score"]["r10"] for r in mine])), 3),
            "p": round(float(np.mean([r["graph"]["score"]["p"] for r in mine])), 3),
            "right_relation": round(
                float(np.mean([r["graph"]["right_relation"] for r in mine])), 3
            ),
        }
        for (family, template), mine in grouped.items()
    ]


def run(args: argparse.Namespace) -> None:
    body = (SET / "queries.jsonl").read_text(encoding="utf-8")
    manifest = json.loads((SET / "manifest.json").read_text(encoding="utf-8"))
    if hashlib.sha256(body.encode()).hexdigest() != manifest["sha256"]:
        raise SystemExit("queries.jsonl changed after it was frozen")
    queries = jsonl(SET / "queries.jsonl")
    # The model is loaded before the artifacts, as in the API: mapping the checkpoint needs
    # its size in free Windows commit, and running out crashes torch (access violation).
    encoder = CachedEncoder(args.out.parent / "query-vectors.npz")
    encoder.encode([q["query"] for q in queries])
    encoder.save()
    service = load_service(encoder, args.qdrant_url)
    pipeline = service.pipeline
    if pipeline.graph["fingerprint"] != manifest["graph_fingerprint"]:
        raise SystemExit("the graph changed since the set was built")
    rows = []
    for number, q in enumerate(queries, 1):
        response = pipeline.search(q["query"])
        shown = shown_products([(h["asset_id"], h["entity_ids"]) for h in response["results"]])
        trace = response["trace"]
        named = {v["id"] for v in trace["values"]}
        wanted = set(q.get("values", ()))
        # "X xuất xứ ở đâu" is answered beside the results: only what it says about X counts.
        answered = (response.get("origin_answer") or {}).get("products", [])
        named |= {o["id"] for p in answered if p["id"] == q["item"] for o in p["origins"]}
        graph_row = {
            "answered_other_product": float(any(p["id"] != q["item"] for p in answered)),
            "all_values_shown": float(bool(wanted) and wanted <= named),
            "shown": shown,
            "status": trace["status"],
            "relation": trace["relation"],
            "right_relation": float(trace["relation"] == q["relation"]),
            "value_shown": float(bool(named & wanted)),
            "score": score(q, shown),
        }
        plain = shown_products(plain_search(pipeline, q["query"]))
        rows.append(
            {
                **{k: q[k] for k in ("id", "family", "kind", "item", "template", "query")},
                "key_size": len(q["key"]),
                "graph": graph_row,
                "plain": {"shown": plain, "score": score(q, plain)},
            }
        )
        if number % 100 == 0:
            print(f"{number}/{len(queries)}", flush=True)
    encoder.save()
    report = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M"),
        "set": manifest,
        "qdrant": os.environ.get("QDRANT_URL", "from .env"),
        "settings": dict(pipeline.settings.__dict__),
        "groups": summarise(rows),
        "by_phrasing": by_phrasing(rows),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    args.out.with_suffix(".rows.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
    )
    for name, entry in report["groups"].items():
        g, p = entry["graph"], entry["plain"]
        print(
            f"{name:<26} n={g['queries']:<4} graph P={g['p']:.3f} R10={g['r10']:.3f} "
            f"hit1={g['hit1']:.3f} | plain P={p['p']:.3f} R10={p['r10']:.3f} hit1={p['hit1']:.3f} "
            f"| relation={entry['right_relation_share']:.2f}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name, func in (("build", build), ("edges", edges), ("run", run)):
        p = sub.add_parser(name)
        p.add_argument("--qdrant-url", default="http://127.0.0.1:6333")
        p.set_defaults(func=func)
        if name == "run":
            p.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if getattr(args, "out", None):
        args.out = args.out.resolve()  # load_service changes the working directory
    args.func(args)


if __name__ == "__main__":
    main()
