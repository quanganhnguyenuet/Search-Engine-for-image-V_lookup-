"""The three search modes on one benchmark: text, image, and text + image (composed).

Task: find the other pictures of one product. Each query is a picture of a product and a short
phrase about it; every mode answers the same information need, so the numbers compare:

  text      POST /search/text       the phrase only
  image     POST /search/image      the picture only
  composed  POST /search/composed   both

The text numbers here are NOT the quality of the text search on its domain: a label phrase and one
wanted product never ask for a relation. For origin, brand and other graph relations use
scripts/bench_graph.py (eval/graph-v1).

Relevant: the other pictures of the same product. The query picture and its near duplicates
(image cosine >= 0.95, the same picture re-hosted) are blocked for all three modes. Text is
built from labels, never the product name:

  type        product type ("Chuột không dây")
  brand_type  product type and brand name when the product has one

Picture:

  clean  the corpus file, shrunk to 512 px as the web page uploads it
  phone  the same, altered like a phone photo (scripts/evaluate_image_search.phone_like)

Two answer keys, since a bare phrase such as "Mì gói ăn liền" names a kind of goods, not
one product:

  product  the other pictures of the query's product ("find this one")
  kind     the pictures of every product whose type label or name holds the product type
           phrase, and with brand_type only those of the brand ("find goods like this").
           A label match favours the text channel, and misses synonyms

Metrics: Recall@10 = relevant in the top 10 / min(10, relevant); nDCG@10 with binary gain;
Hit@1. Latency is the client time of each request through the API's routes (in process, no
network), one request at a time, with the server's own stage timings.

Products are split in two halves by a hash of the id: ``tune`` chooses the composed weights on
dev, ``run`` reports on test.

Both commands load both models: stop the API first on a 16 GB machine. Read only: nothing is
written to Qdrant or to the admin files.

  python scripts/benchmark_modes.py tune --out <tune.json>
  python scripts/benchmark_modes.py run --out <run.json>
"""

from __future__ import annotations

import argparse
import contextlib
import io
import itertools
import json
import math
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

from evaluate_image_search import NEAR_DUPLICATE, half, phone_like, shrink  # noqa: E402
from tune_fusion import paired_bootstrap  # noqa: E402
from tune_text_search import Catalogue, binary_metrics  # noqa: E402

from visualseek_retrieval.composed_search import (  # noqa: E402
    ComposedSettings,
    TextIntent,
    channel_scores,
    rank_composed,
)
from visualseek_retrieval.text import normalize  # noqa: E402

K = 10
TEXTS = ("type", "brand_type")
IMAGES = ("clean", "phone")
UPLOAD_SIDE = 512
TEXT_WEIGHTS = (0.0, 0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0)
CLIP_SHARES = (0.0, 0.25, 0.5, 0.75, 1.0)
TARGET_BONUSES = (0.0, 0.5, 1.0, 2.0, 3.0)
STAGES = (
    "decode",
    "embed_image",
    "embed_query",
    "embed_text_image",
    "s1_spotting",
    "s2_expand",
    "understand",
    "qdrant",
    "similarity",
    "rank",
    "total",
)


def load_service():
    """The search service exactly as the API builds it, uploads and hidden images included."""
    os.chdir(ROOT)  # .env and the relative artifact paths
    from visualseek_api.application.admin import AdminService
    from visualseek_api.application.search import SearchService
    from visualseek_api.core.config import get_settings

    settings = get_settings()
    admin = AdminService(settings)
    # Read only: an upload whose entity changed would be re-embedded and written to Qdrant.
    admin._refresh_upload = lambda service, row, vectors: row
    service = SearchService.load(settings)
    admin.prepare(service)
    return service


def metrics(ranked: list[str], owners: dict, truth: set[str], relevant: int) -> dict:
    ok = [bool(owners.get(asset_id, frozenset()) & truth) for asset_id in ranked[:K]]
    ideal = min(K, relevant)
    dcg = sum(1 / math.log2(i + 2) for i, good in enumerate(ok) if good)
    idcg = sum(1 / math.log2(i + 2) for i in range(ideal))
    return {
        "recall10": sum(ok) / ideal,
        "ndcg10": dcg / idcg,
        "hit1": float(bool(ok) and ok[0]),
        "hit10": float(any(ok)),
    }


def query_text(product_type: str, brand: str | None) -> str:
    if not brand or normalize(brand) in normalize(product_type):
        return product_type
    return f"{product_type} {brand}"


def build_queries(service, split: str, n: int, seed: int) -> tuple[list[dict], dict]:
    """One picture of each sampled product of the split, with its texts and relevant images."""
    pipeline = service.pipeline
    fusion = pipeline.fusion
    blocked = frozenset(pipeline.review.blocked_assets)
    owners = {a: frozenset(service._entities_of(a, blocked)) for a in fusion.asset_ids}
    by_product: dict[str, list[str]] = defaultdict(list)
    for asset_id, entity_ids in owners.items():
        for entity_id in entity_ids:
            by_product[entity_id].append(asset_id)
    labels = service.categories["entities"]
    rng = random.Random(seed)
    products = sorted(
        e
        for e, assets in by_product.items()
        if half(e) == split
        and len(assets) >= 2
        and e in pipeline.entities
        and (labels.get(e) or {}).get("product_type")
    )
    rng.shuffle(products)
    queries = []
    for product in products:
        if len(queries) == n:
            break
        pictures = [
            a
            for a in sorted(by_product[product])
            if min(owners[a]) == product and (path := service.image_file(a)) and path.exists()
        ]
        if not pictures:
            continue
        asset_id = rng.choice(pictures)
        cosines = fusion.img @ fusion.img[fusion.row[asset_id]]
        hidden = {fusion.asset_ids[i] for i in np.flatnonzero(cosines >= NEAR_DUPLICATE)}
        hidden.add(asset_id)
        truth = set(owners[asset_id])
        relevant = {a for e in truth for a in by_product[e]} - hidden
        if not relevant:
            continue
        entity = pipeline.entities[product]
        brand = pipeline.brands.get(entity.get("brand_id") or "", {}).get("name")
        product_type = labels[product]["product_type"].strip()
        queries.append(
            {
                "qid": f"{split}-{len(queries):04d}",
                "asset_id": asset_id,
                "product": product,
                "name": entity["name"],
                "brand": brand,
                "texts": {"type": product_type, "brand_type": query_text(product_type, brand)},
                "truth": sorted(truth),
                "relevant": len(relevant),
                "hidden": sorted(hidden),
            }
        )
    facts = {
        "split": split,
        "queries": len(queries),
        "with_brand": sum(bool(q["brand"]) for q in queries),
        # how often the "product type" label already says the whole product name
        "type_contains_name": sum(
            normalize(q["name"]) in normalize(q["texts"]["type"]) for q in queries
        ),
        "relevant_median": float(np.median([q["relevant"] for q in queries])),
        "seed": seed,
    }
    return queries, facts


def kind_relevant(service, catalogue, query: dict) -> dict[str, set[str]]:
    """The "kind" answer key of a query, per text style, without the hidden pictures."""
    entities = service.pipeline.entities
    brand = entities[query["product"]].get("brand_id")
    products = catalogue.products_of_kind(query["texts"]["type"])
    of_brand = {p for p in products if entities[p].get("brand_id") == brand} if brand else products
    hidden = set(query["hidden"])
    return {
        kind: set().union(*(catalogue.assets[p] for p in chosen)) - hidden
        for kind, chosen in (("type", products), ("brand_type", of_brand))
    }


def mean(rows: list[dict]) -> dict:
    return {key: round(float(np.mean([r[key] for r in rows])), 4) for key in rows[0]}


# ---- tune --------------------------------------------------------------------------------------
def tune(args: argparse.Namespace) -> None:
    service = load_service()
    pipeline = service.pipeline
    fusion = pipeline.fusion
    blocked = frozenset(pipeline.review.blocked_assets)
    owners = {a: frozenset(service._entities_of(a, blocked)) for a in fusion.asset_ids}
    shown = {a: sorted(e) for a, e in owners.items()}
    queries, facts = build_queries(service, "dev", args.n, args.seed)
    configs = [(0.0, 0.5, bonus) for bonus in TARGET_BONUSES] + list(
        itertools.product(TEXT_WEIGHTS[1:], CLIP_SHARES, TARGET_BONUSES)
    )
    results: dict[tuple, dict[str, list[dict]]] = {c: defaultdict(list) for c in configs}
    started = time.perf_counter()
    for count, q in enumerate(queries, 1):
        row = fusion.row[q["asset_id"]]
        texts = [q["texts"][kind] for kind in TEXTS]
        doc_vectors = pipeline.encoder.encode(texts)
        clip_vectors = pipeline.image_encoder.encode(texts)
        for kind, text, doc, clip in zip(TEXTS, texts, doc_vectors, clip_vectors, strict=True):
            plan = pipeline.plan(text, pipeline.spotter.spot(text, doc))
            intent = TextIntent.from_plan(plan, pipeline.review.canonical)
            # The stored vector of the picture: the same as uploading the clean file again.
            scores = channel_scores(fusion, fusion.img[row], clip, doc)
            masks: dict[frozenset, np.ndarray] = {}

            def rows_showing(wanted: frozenset[str], masks=masks) -> np.ndarray:
                if wanted not in masks:
                    masks[wanted] = service._rows_showing(wanted)
                return masks[wanted]

            for config in configs:
                ranking = rank_composed(
                    scores,
                    fusion.asset_ids,
                    shown.get,
                    rows_showing,
                    intent,
                    ComposedSettings(*config),
                    exclude=q["hidden"],
                )
                results[config][kind].append(
                    metrics([a for a, _ in ranking.hits], owners, set(q["truth"]), q["relevant"])
                )
        if count % 50 == 0:
            print(f"{count}/{len(queries)} {time.perf_counter() - started:.0f}s", flush=True)

    table = []
    for config, by_kind in results.items():
        per_kind = {kind: mean(rows) for kind, rows in by_kind.items()}
        table.append(
            {
                "text_weight": config[0],
                "clip_share": config[1],
                "target_bonus": config[2],
                "ndcg10": round(float(np.mean([per_kind[k]["ndcg10"] for k in TEXTS])), 4),
                "recall10": round(float(np.mean([per_kind[k]["recall10"] for k in TEXTS])), 4),
                "by_text": per_kind,
            }
        )
    # Best nDCG@10 over both text styles; a tie goes to the weaker steering.
    table.sort(key=lambda r: (-r["ndcg10"], r["text_weight"] + r["target_bonus"]))
    image_only = next(r for r in table if r["text_weight"] == 0 and r["target_bonus"] == 0)
    report = {"facts": facts, "chosen": table[0], "image_only": image_only, "table": table}
    write(args.out, report)
    for r in [*table[:8], image_only]:
        print(
            f"w={r['text_weight']:<4} clip={r['clip_share']:<4} named={r['target_bonus']:<3} "
            f"nDCG@10={r['ndcg10']:.4f} R@10={r['recall10']:.4f}"
        )


# ---- run ---------------------------------------------------------------------------------------
def pictures(service, query: dict, rng: random.Random) -> dict[str, bytes]:
    from PIL import Image

    data = service.image_file(query["asset_id"]).read_bytes()
    with Image.open(io.BytesIO(data)) as source:
        source.seek(0)
        altered = phone_like(source.convert("RGB"), rng)
    return {"clean": shrink(data, UPLOAD_SIDE), "phone": shrink(altered, UPLOAD_SIDE)}


def send(client, mode: str, text: str | None, picture: bytes | None) -> tuple[float, dict]:
    files = {"file": ("query.jpg", picture, "image/jpeg")} if picture else None
    tick = time.perf_counter()
    if mode == "text":
        response = client.post("/api/v1/search/text", json={"query": text})
    elif mode == "image":
        response = client.post("/api/v1/search/image", files=files)
    else:
        response = client.post("/api/v1/search/composed", files=files, data={"query": text})
    ms = (time.perf_counter() - tick) * 1000
    response.raise_for_status()  # a failed request must stop the run, not score as empty
    return ms, response.json()


def requests_of(query: dict, uploads: dict[str, bytes]) -> list[tuple]:
    """(mode, condition, text, picture). The text mode has no picture condition."""
    out = [("text", (None, kind), query["texts"][kind], None) for kind in TEXTS]
    out += [("image", (image, None), None, uploads[image]) for image in IMAGES]
    out += [
        ("composed", (image, kind), query["texts"][kind], uploads[image])
        for image in IMAGES
        for kind in TEXTS
    ]
    return out


def percentiles(values: list[float]) -> dict:
    data = np.asarray(values)
    return {
        "n": len(values),
        "p50": round(float(np.percentile(data, 50)), 1),
        "p95": round(float(np.percentile(data, 95)), 1),
        "mean": round(float(data.mean()), 1),
    }


def run_paced(client, service, queries: list[dict], think: float, seed: int) -> dict | None:
    """One request every ``think`` seconds, like a person reading results. Between requests an
    idle laptop GPU lowers its clocks, which back-to-back runs never show. Clean picture and
    brand_type text; nothing is scored, so the near duplicates stay searchable."""
    if not queries:
        return None
    rng, order = random.Random(seed + 3), random.Random(seed + 4)
    times: dict[str, list[float]] = defaultdict(list)
    for q in queries:
        picture = pictures(service, q, rng)["clean"]
        text = q["texts"]["brand_type"]
        requests = [("text", text, None), ("image", None, picture), ("composed", text, picture)]
        order.shuffle(requests)
        for mode, words, upload in requests:
            time.sleep(think)
            times[mode].append(send(client, mode, words, upload)[0])
    return {
        "think_seconds": think,
        "modes": {mode: percentiles(times[mode]) for mode in ("text", "image", "composed")},
    }


def run(args: argparse.Namespace) -> None:
    from fastapi.testclient import TestClient

    from visualseek_api.core.auth import current_user
    from visualseek_api.main import app

    service = load_service()
    pipeline = service.pipeline
    base_blocked = list(pipeline.review.blocked_assets)
    owners = {
        a: frozenset(service._entities_of(a, frozenset(base_blocked)))
        for a in pipeline.fusion.asset_ids
    }
    queries, facts = build_queries(service, args.split, args.n, args.seed)
    warmup, _ = build_queries(service, "dev", args.warmup, args.seed + 1)

    @contextlib.asynccontextmanager
    async def no_lifespan(_app):
        yield  # the service is loaded above; the real lifespan would also resume CSV imports

    app.router.lifespan_context = no_lifespan
    app.state.search = service
    app.dependency_overrides[current_user] = lambda: None  # in process only, no open port

    catalogue = Catalogue(service)
    answers = {q["qid"]: kind_relevant(service, catalogue, q) for q in queries}
    facts["kind_relevant_median"] = {
        kind: float(np.median([len(answers[q["qid"]][kind]) for q in queries])) for kind in TEXTS
    }
    rows: list[dict] = []
    rng, order = random.Random(args.seed), random.Random(args.seed + 2)
    with TestClient(app) as client:
        for q in warmup:
            for mode, _, text, picture in requests_of(q, pictures(service, q, rng)):
                send(client, mode, text, picture)
        started = time.perf_counter()
        for count, q in enumerate(queries, 1):
            requests = requests_of(q, pictures(service, q, rng))
            order.shuffle(requests)  # no mode always runs first on a fresh query
            pipeline.review.blocked_assets = sorted({*base_blocked, *q["hidden"]})
            try:
                for mode, (image, kind), text, picture in requests:
                    ms, body = send(client, mode, text, picture)
                    ranked = [hit["asset_id"] for hit in body["results"]]
                    if set(ranked) & set(q["hidden"]):
                        raise RuntimeError(f"{mode} returned a hidden image for {q['qid']}")
                    rows.append(
                        {
                            "qid": q["qid"],
                            "mode": mode,
                            "image": image,
                            "text": kind,
                            "ms": round(ms, 2),
                            "timings": body["timings"],
                            "results": len(ranked),
                            "ids": ranked,
                            "metrics": metrics(ranked, owners, set(q["truth"]), q["relevant"]),
                            "kind_metrics": {
                                style: binary_metrics(ranked, answers[q["qid"]][style])
                                for style in TEXTS
                            },
                        }
                    )
            finally:
                pipeline.review.blocked_assets = base_blocked
            if count % 50 == 0:
                print(f"{count}/{len(queries)} {time.perf_counter() - started:.0f}s", flush=True)
        paced = run_paced(client, service, queries[: args.paced], args.think, args.seed)

    report = summarise(rows, queries)
    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "facts": facts,
        "environment": environment(service),
        "composed_settings": ComposedSettings().__dict__,
        **report,
        "paced": paced,
    }
    write(args.out, report)
    detail = args.out.with_suffix(".rows.jsonl")
    detail.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
    )
    (args.out.with_suffix(".queries.jsonl")).write_text(
        "".join(json.dumps(q, ensure_ascii=False) + "\n" for q in queries), encoding="utf-8"
    )
    print(markdown(report))


def summarise(rows: list[dict], queries: list[dict]) -> dict:
    def pick(mode: str, image: str, text: str) -> dict[str, dict]:
        """qid -> row of one mode under one condition."""
        want_image = None if mode == "text" else image
        want_text = None if mode == "image" else text
        return {
            r["qid"]: r
            for r in rows
            if r["mode"] == mode and r["image"] == want_image and r["text"] == want_text
        }

    qids = [q["qid"] for q in queries]
    conditions = {}
    for image, text in itertools.product(IMAGES, TEXTS):
        runs = {mode: pick(mode, image, text) for mode in ("text", "image", "composed")}
        block = {"modes": {}, "composed_minus": {}}
        for mode, found in runs.items():
            ordered = [found[qid] for qid in qids]
            kinds = mean([r["kind_metrics"][text] for r in ordered])
            block["modes"][mode] = {
                **mean([r["metrics"] for r in ordered]),
                **{f"kind_{key}": value for key, value in kinds.items()},
                "latency_ms": percentiles([r["ms"] for r in ordered]),
            }
        for other in ("text", "image"):
            block["composed_minus"][other] = {}
            for answer, key in itertools.product(("product", "kind"), ("recall10", "ndcg10")):

                def value(row, answer=answer, key=key, text=text):
                    found = row["metrics"] if answer == "product" else row["kind_metrics"][text]
                    return found[key]

                diffs = [value(runs["composed"][qid]) - value(runs[other][qid]) for qid in qids]
                block["composed_minus"][other][f"{answer}_{key}"] = {
                    "delta": round(float(np.mean(diffs)), 4),
                    "ci95": paired_bootstrap(diffs),
                    "wins": sum(d > 1e-9 for d in diffs),
                    "losses": sum(d < -1e-9 for d in diffs),
                }
        conditions[f"{image}+{text}"] = block

    latency = {}
    for mode in ("text", "image", "composed"):
        mine = [r for r in rows if r["mode"] == mode]
        stages = {
            stage: [r["timings"][stage] for r in mine if stage in r["timings"]] for stage in STAGES
        }
        latency[mode] = {
            "client_ms": percentiles([r["ms"] for r in mine]),
            "stage_p50_ms": {
                stage: round(float(np.median(v)), 1) for stage, v in stages.items() if v
            },
        }
    return {"conditions": conditions, "latency": latency}


def environment(service) -> dict:
    import torch

    gpu = torch.cuda.get_device_name(0) if torch.cuda.is_available() else None
    return {
        "gpu": gpu,
        "images": len(service.pipeline.fusion.asset_ids),
        "graph_fingerprint": service.info["graph_fingerprint"],
        "qdrant_transport": service.info["qdrant_transport"],
        "encoder_device": service.info["encoder_device"],
    }


def markdown(report: dict) -> str:
    lines = []
    for name, block in report["conditions"].items():
        lines += [
            f"\n### {name}",
            "| mode | Recall@10 | nDCG@10 | Hit@1 | kind R@10 | kind nDCG@10 | p50 ms | p95 ms |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for mode, m in block["modes"].items():
            lines.append(
                f"| {mode} | {m['recall10']:.3f} | {m['ndcg10']:.3f} | {m['hit1']:.3f} "
                f"| {m['kind_recall10']:.3f} | {m['kind_ndcg10']:.3f} "
                f"| {m['latency_ms']['p50']:.0f} | {m['latency_ms']['p95']:.0f} |"
            )
    lines += [
        "\n### latency, all conditions",
        "| mode | n | p50 ms | p95 ms |",
        "|---|---|---|---|",
    ]
    for mode, m in report["latency"].items():
        c = m["client_ms"]
        lines.append(f"| {mode} | {c['n']} | {c['p50']:.0f} | {c['p95']:.0f} |")
    if paced := report.get("paced"):
        lines += [
            f"\n### latency, one request every {paced['think_seconds']:.0f} s",
            "| mode | n | p50 ms | p95 ms |",
            "|---|---|---|---|",
        ]
        for mode, c in paced["modes"].items():
            lines.append(f"| {mode} | {c['n']} | {c['p50']:.0f} | {c['p95']:.0f} |")
    return "\n".join(lines)


def write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("tune", help="choose the composed weights on the dev products")
    p.add_argument("--n", type=int, default=400)
    p.add_argument("--seed", type=int, default=11)
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(func=tune)
    p = sub.add_parser("run", help="score and time the three modes")
    p.add_argument("--split", choices=("dev", "test"), default="test")
    p.add_argument("--n", type=int, default=500)
    p.add_argument("--warmup", type=int, default=5)
    p.add_argument("--paced", type=int, default=30, help="queries also timed with pauses")
    p.add_argument("--think", type=float, default=5.0, help="seconds between paced requests")
    p.add_argument("--seed", type=int, default=23)
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(func=run)
    args = parser.parse_args()
    args.out = args.out.resolve()  # load_service changes the working directory
    args.func(args)


if __name__ == "__main__":
    main()
