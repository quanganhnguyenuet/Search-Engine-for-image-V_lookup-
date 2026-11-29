"""Accuracy of image to image search (visualseek_retrieval.image_search), three ways.

loo       leave-one-out on the stored corpus vectors, no model needed: each query is a corpus
          image, the answer is the other images of its product. Near duplicates of the query
          (cosine >= 0.95, the same picture re-hosted) are removed from the ranking, so a hit
          is another view of the product. Products are split in two halves by a hash of the
          entity id: tune on --split dev, report --split test once.
fetch     download an external set from candidate_images_part_04_yes.csv: images of products
          the collection has (positives; files byte-identical to a corpus image are dropped,
          and since the corpus was built from these CSVs few remain) and of products it does
          not have (negatives, to calibrate the "weak match" warning).
external  run the fetched set through the same decoder, SigLIP2 image tower and ranking as the
          API. Needs the GPU and ~2 GB of RAM: stop the API first on a 16 GB machine.
robust    test-split corpus images altered like a phone photo of a screen or a shelf (crop,
          tilt, light, blur, JPEG, background), searched with the original and its near
          duplicates removed. Same model needs as external.

python scripts/evaluate_image_search.py loo --split dev
python scripts/evaluate_image_search.py fetch
python scripts/evaluate_image_search.py external [--shrink 512] [--flip]
python scripts/evaluate_image_search.py robust [--n 300] [--flip]
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import random
import sys
import time
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages/retrieval/src"))

from visualseek_retrieval.entity_review import EntityReview  # noqa: E402
from visualseek_retrieval.image_search import (  # noqa: E402
    ImageSearchSettings,
    InvalidImage,
    rank_images,
    read_query_image,
)

ARTIFACTS = ROOT / "data/processed/products-v1/search"
REVIEW = ROOT / "services/api/src/visualseek_api/application/products-v1-identity-review.json"
EXTERNAL = ROOT / "data/processed/products-v1/eval/image-query-v1"
CSV_PATH = ROOT / "candidate_images_part_04_yes.csv"
NEAR_DUPLICATE = 0.95


class Corpus:
    def __init__(self) -> None:
        graph = json.loads((ARTIFACTS / "graph.json").read_text(encoding="utf-8"))
        review_path = ARTIFACTS / "identity_review.json"
        review_path = review_path if review_path.exists() else REVIEW
        self.review = EntityReview.load(graph, review_path.read_bytes())
        rows = [
            json.loads(line)
            for line in (ARTIFACTS / "doc_texts.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        self.asset_ids = [row["asset_id"] for row in rows]
        self.img = np.load(ARTIFACTS / "img_siglip2.npy").astype(np.float32)
        blocked = set(self.review.blocked_assets)
        self.entities = {
            row["asset_id"]: frozenset(
                self.review.result_ids(row["asset_id"], row.get("entity_ids") or [])
            )
            for row in rows
            if row["asset_id"] not in blocked
        }
        self.by_product: dict[str, list[int]] = defaultdict(list)
        for i, asset_id in enumerate(self.asset_ids):
            for entity in self.entities.get(asset_id, ()):
                self.by_product[entity].append(i)

    def product_of(self, asset_id: str) -> str | None:
        ids = self.entities.get(asset_id)
        return min(ids) if ids else None


def half(entity_id: str) -> str:
    return "dev" if int(hashlib.sha256(entity_id.encode()).hexdigest(), 16) % 2 == 0 else "test"


def score_query(corpus: Corpus, ranking, truth: set[str], relevant: int) -> dict:
    ok = [bool(corpus.entities[a] & truth) for a, _ in ranking.hits]
    return {
        "hit1": float(bool(ok) and ok[0]),
        "product_in_hits": float(any(ok)),
        "product_list_top1": float(
            bool(ranking.products) and ranking.products[0].entity_id in truth
        ),
        "product_list_top5": float(any(p.entity_id in truth for p in ranking.products)),
        "recall10": sum(ok) / min(10, relevant) if relevant else 0.0,
        "precision10": sum(ok) / 10,
        "confident": float(ranking.confident),
        "best_cosine": ranking.best_cosine or 0.0,
    }


def summary(rows: list[dict]) -> dict:
    keys = [k for k in rows[0] if k != "best_cosine"] if rows else []
    out = {"n": len(rows)}
    for key in keys:
        values = np.array([r[key] for r in rows])
        boot = np.random.default_rng(0).choice(values, (1000, len(values))).mean(1)
        out[key] = [
            round(float(values.mean()), 3),
            round(float(np.quantile(boot, 0.025)), 3),
            round(float(np.quantile(boot, 0.975)), 3),
        ]
    return out


def plain_order(settings: ImageSearchSettings) -> ImageSearchSettings:
    """Cosine order with no product grouping (the product list is still built)."""
    return replace(settings, group_by_product=False)


def loo(args) -> None:
    corpus = Corpus()
    rng = random.Random(args.seed)
    queries = [
        i
        for i, a in enumerate(corpus.asset_ids)
        if (ids := corpus.entities.get(a))
        and half(min(ids)) == args.split
        and any(len(corpus.by_product[e]) >= 2 for e in ids)
    ]
    queries = rng.sample(queries, min(args.n, len(queries)))
    base = ImageSearchSettings()
    variants = {
        "plain_cosine": plain_order(base),
        "grouped (default)": base,
        "always_fill_best": replace(base, confident_margin=-1e9),
    }
    if args.grid:
        for margin in (0.0, 0.01, 0.02, 0.03, 0.05):
            for lead, other in ((4, 2), (5, 3), (3, 2)):
                variants[f"margin={margin} lead={lead} other={other}"] = replace(
                    base, confident_margin=margin, lead_slots=lead, other_slots=other
                )
    results = defaultdict(list)
    started = time.perf_counter()
    for i in queries:
        asset_id = corpus.asset_ids[i]
        truth = set(corpus.entities[asset_id])
        cos = corpus.img @ corpus.img[i]
        dup = {corpus.asset_ids[j] for j in np.flatnonzero(cos >= NEAR_DUPLICATE)}
        relevant = len({corpus.asset_ids[j] for e in truth for j in corpus.by_product[e]} - dup)
        if not relevant:
            continue
        for name, settings in variants.items():
            ranking = rank_images(
                corpus.img,
                corpus.asset_ids,
                corpus.img[i],
                corpus.product_of,
                settings,
                exclude=dup,
            )
            results[name].append(score_query(corpus, ranking, truth, relevant))
    elapsed = (time.perf_counter() - started) * 1000 / max(1, len(queries) * len(variants))
    report = {
        "split": args.split,
        "queries": len(queries),
        "ms_per_ranking": round(elapsed, 2),
        "variants": {name: summary(rows) for name, rows in results.items()},
    }
    print(json.dumps(report, ensure_ascii=False, indent=1))
    if args.out:
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")


def fetch(args) -> None:
    corpus = Corpus()
    known = {e for e, rows in corpus.by_product.items() if rows}
    graph_ids = {
        e["id"]
        for e in json.loads((ARTIFACTS / "graph.json").read_text(encoding="utf-8"))["entities"]
    }
    by_entity: dict[str, list[dict]] = defaultdict(list)
    negatives: dict[str, list[dict]] = defaultdict(list)
    with CSV_PATH.open(encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            entity = corpus.review.canonical(row["Entity_ID"])
            if entity in known:
                by_entity[entity].append(row)
            elif row["Entity_ID"] not in graph_ids:
                negatives[row["Entity_ID"]].append(row)
    rng = random.Random(args.seed)
    picks = []
    for entity in sorted(by_entity):
        for row in rng.sample(by_entity[entity], min(args.per_entity, len(by_entity[entity]))):
            picks.append({"entity_id": entity, "name": row["Tên entity"], "url": row["URL ảnh"]})
    for entity in rng.sample(sorted(negatives), min(args.negatives, len(negatives))):
        row = rng.choice(negatives[entity])
        picks.append({"entity_id": None, "name": row["Tên entity"], "url": row["URL ảnh"]})
    out = EXTERNAL / "images"
    out.mkdir(parents=True, exist_ok=True)
    corpus_ids = set(corpus.asset_ids)

    def download(pick: dict) -> dict | None:
        request = urllib.request.Request(
            pick["url"],
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) image-eval",
                "Accept": "image/*",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                data = response.read(10 * 1024 * 1024 + 1)
            if len(data) > 10 * 1024 * 1024:
                return None
            read_query_image(data)
        except (OSError, InvalidImage, ValueError):
            return None
        sha = hashlib.sha256(data).hexdigest()
        if sha in corpus_ids:  # the very same file is in the collection
            return None
        (out / sha).write_bytes(data)
        return {**pick, "file": sha}

    with ThreadPoolExecutor(8) as pool:
        rows = [row for row in pool.map(download, picks) if row]
    seen, manifest = set(), []
    for row in rows:
        if row["file"] not in seen:
            seen.add(row["file"])
            manifest.append(row)
    path = EXTERNAL / "manifest.jsonl"
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in manifest), "utf-8")
    print(
        f"picked {len(picks)}, saved {len(manifest)} "
        f"({sum(r['entity_id'] is not None for r in manifest)} positives) -> {path}"
    )


def shrink(data: bytes, side: int) -> bytes:
    """What the web page sends: longest side at most ``side``, JPEG quality 0.9."""
    from PIL import Image, ImageOps

    image = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    image.thumbnail((side, side), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=90)
    return buffer.getvalue()


def external(args) -> None:
    from PIL import ImageOps

    from visualseek_retrieval.image_text import ImageTextEncoder

    corpus = Corpus()
    manifest = [
        json.loads(line)
        for line in (EXTERNAL / "manifest.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    encoder = ImageTextEncoder(device="cuda")
    settings = ImageSearchSettings()
    groups = defaultdict(list)
    negative_best, positive_best = [], []
    timings = defaultdict(list)
    for row in manifest:
        data = (EXTERNAL / "images" / row["file"]).read_bytes()
        if args.shrink:
            data = shrink(data, args.shrink)
        tick = time.perf_counter()
        image = read_query_image(data)
        timings["decode"].append((time.perf_counter() - tick) * 1000)
        tick = time.perf_counter()
        images = [image, ImageOps.mirror(image)] if args.flip else [image]
        vectors = encoder.encode_images(images)
        vector = vectors.mean(0)
        vector /= np.linalg.norm(vector)
        timings["embed_image"].append((time.perf_counter() - tick) * 1000)
        tick = time.perf_counter()
        ranking = rank_images(corpus.img, corpus.asset_ids, vector, corpus.product_of, settings)
        timings["rank"].append((time.perf_counter() - tick) * 1000)
        if row["entity_id"] is None:
            negative_best.append(ranking.best_cosine or 0.0)
            continue
        truth = {row["entity_id"]}
        relevant = len(corpus.by_product[row["entity_id"]])
        rows_of = corpus.by_product[row["entity_id"]]
        near = float((corpus.img[rows_of] @ vector).max()) >= NEAR_DUPLICATE
        result = score_query(corpus, ranking, truth, relevant)
        positive_best.append(ranking.best_cosine or 0.0)
        groups["all"].append(result)
        groups[
            "new view (no corpus near-duplicate)" if not near else "re-hosted corpus image"
        ].append(result)
    report = {
        "shrink": args.shrink,
        "flip": args.flip,
        "groups": {name: summary(rows) for name, rows in groups.items()},
        "ms_p50": {k: round(float(np.median(v)), 1) for k, v in timings.items()},
        "ms_p95": {k: round(float(np.quantile(v, 0.95)), 1) for k, v in timings.items()},
        "best_cosine_quantiles": {
            "positives": [
                round(float(np.quantile(positive_best, q)), 3) for q in (0.05, 0.1, 0.25, 0.5)
            ],
            "negatives": [
                round(float(np.quantile(negative_best, q)), 3) for q in (0.5, 0.75, 0.9, 0.95)
            ]
            if negative_best
            else [],
        },
    }
    if negative_best:
        for threshold in (0.70, 0.75, 0.78, 0.80, 0.82, 0.85):
            report.setdefault("weak_match_threshold", {})[str(threshold)] = {
                "positives_flagged": round(float(np.mean(np.array(positive_best) < threshold)), 3),
                "negatives_flagged": round(float(np.mean(np.array(negative_best) < threshold)), 3),
            }
    print(json.dumps(report, ensure_ascii=False, indent=1))
    if args.out:
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")


def phone_like(image, rng: random.Random):
    """One random alteration of the kind a phone photo adds to a product picture."""
    from PIL import Image, ImageEnhance, ImageFilter

    width, height = image.size
    keep = rng.uniform(0.70, 0.95)
    w, h = int(width * keep), int(height * keep)
    left, top = rng.randint(0, width - w), rng.randint(0, height - h)
    image = image.crop((left, top, left + w, top + h))
    image = image.rotate(
        rng.uniform(-12, 12),
        resample=Image.Resampling.BICUBIC,
        expand=True,
        fillcolor=tuple(rng.randint(90, 230) for _ in range(3)),
    )
    pad = int(max(image.size) * rng.uniform(0.0, 0.25))
    canvas = Image.new(
        "RGB",
        (image.width + 2 * pad, image.height + 2 * pad),
        tuple(rng.randint(60, 240) for _ in range(3)),
    )
    canvas.paste(image, (pad, pad))
    image = ImageEnhance.Brightness(canvas).enhance(rng.uniform(0.7, 1.3))
    image = ImageEnhance.Contrast(image).enhance(rng.uniform(0.75, 1.25))
    image = ImageEnhance.Color(image).enhance(rng.uniform(0.7, 1.3))
    if rng.random() < 0.5:
        image = image.filter(ImageFilter.GaussianBlur(rng.uniform(0.5, 1.5)))
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=rng.randint(55, 85))
    return buffer.getvalue()


def robust(args) -> None:
    from PIL import Image, ImageOps

    from visualseek_retrieval.image_text import ImageTextEncoder

    corpus = Corpus()
    image_root = Path(
        json.loads((ARTIFACTS.parent / "manifest.json").read_text(encoding="utf-8"))["image_root"]
    )
    paths = {
        json.loads(line)["asset_id"]: json.loads(line)["image_path"]
        for line in (ARTIFACTS / "doc_texts.jsonl").read_text(encoding="utf-8").splitlines()
    }
    rng = random.Random(args.seed)
    queries = [
        i
        for i, a in enumerate(corpus.asset_ids)
        if (ids := corpus.entities.get(a))
        and half(min(ids)) == "test"
        and any(len(corpus.by_product[e]) >= 2 for e in ids)
    ]
    queries = rng.sample(queries, min(args.n, len(queries)))
    encoder = ImageTextEncoder(device="cuda")
    base = ImageSearchSettings()
    variants = {"plain_cosine": plain_order(base), "grouped (default)": base}
    results = defaultdict(list)
    self_cosines = []
    for i in queries:
        asset_id = corpus.asset_ids[i]
        try:
            with Image.open(image_root / paths[asset_id]) as source:
                source.seek(0)
                original = source.convert("RGB")
        except OSError:
            continue
        image = read_query_image(phone_like(original, rng))
        images = [image, ImageOps.mirror(image)] if args.flip else [image]
        vector = encoder.encode_images(images).mean(0)
        vector /= np.linalg.norm(vector)
        self_cosines.append(float(corpus.img[i] @ vector))
        truth = set(corpus.entities[asset_id])
        cos = corpus.img @ corpus.img[i]
        dup = {corpus.asset_ids[j] for j in np.flatnonzero(cos >= NEAR_DUPLICATE)}
        relevant = len({corpus.asset_ids[j] for e in truth for j in corpus.by_product[e]} - dup)
        if not relevant:
            continue
        for name, settings in variants.items():
            ranking = rank_images(
                corpus.img, corpus.asset_ids, vector, corpus.product_of, settings, exclude=dup
            )
            results[name].append(score_query(corpus, ranking, truth, relevant))
    report = {
        "flip": args.flip,
        "cosine_to_unaltered_original_p50": round(float(np.median(self_cosines)), 3),
        "variants": {name: summary(rows) for name, rows in results.items()},
    }
    print(json.dumps(report, ensure_ascii=False, indent=1))
    if args.out:
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("loo")
    p.add_argument("--split", choices=("dev", "test"), default="dev")
    p.add_argument("--n", type=int, default=2000)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument(
        "--grid", action="store_true", help="also try other grouping settings (dev only)"
    )
    p.add_argument("--out")
    p.set_defaults(func=loo)
    p = sub.add_parser("fetch")
    p.add_argument("--per-entity", type=int, default=3)
    p.add_argument("--negatives", type=int, default=300)
    p.add_argument("--seed", type=int, default=2026)
    p.set_defaults(func=fetch)
    p = sub.add_parser("external")
    p.add_argument("--shrink", type=int, default=0, help="resize like the web page (e.g. 512)")
    p.add_argument("--flip", action="store_true", help="average with the mirrored image")
    p.add_argument("--out")
    p.set_defaults(func=external)
    p = sub.add_parser("robust")
    p.add_argument("--n", type=int, default=300)
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--flip", action="store_true", help="average with the mirrored image")
    p.add_argument("--out")
    p.set_defaults(func=robust)
    args = parser.parse_args()
    if getattr(args, "grid", False) and args.split == "test":
        parser.error("tune on dev only")
    args.func(args)


if __name__ == "__main__":
    main()
