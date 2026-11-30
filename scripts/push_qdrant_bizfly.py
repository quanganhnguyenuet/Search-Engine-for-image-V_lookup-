"""Push the local search collection (corpus + admin uploads) to a remote Qdrant.

By default only the points the remote collection does not have are uploaded, so points that
admin releases changed on the remote are left alone. ``--overwrite`` writes every local point
again; ``--recreate`` drops the collection first. ``--dry-run`` only reports.

Reads QDRANT_URL and QDRANT_API_KEY from .env unless given as flags. The Bizfly Qdrant listens
on the server's loopback only, so open the SSH tunnel first (scripts/qdrant_tunnel.ps1).

Designed for a 2 GB RAM cloud server: stores vectors and HNSW on disk (mmap) so RAM stays low,
and never modifies local manifest files.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages" / "retrieval" / "src"))

from qdrant_client import models  # noqa: E402

from visualseek_retrieval import lexical  # noqa: E402
from visualseek_retrieval.encoder import DIM  # noqa: E402
from visualseek_retrieval.entity_review import EntityReview  # noqa: E402
from visualseek_retrieval.qdrant_store import (  # noqa: E402
    COLLECTION,
    DENSE,
    IMAGE,
    IMAGE_DIM,
    PAYLOAD_INDEXES,
    SPARSE,
    connect,
    point_id,
)

# point id -> builds the point; built lazily so only one batch of vectors is in memory as lists.
Plan = dict[str, Callable[[], models.PointStruct]]


def load_env(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() and not key.strip().startswith("#"):
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def make_point(
    asset_id: str, text: str, avg_length: float, dense, image, payload: dict
) -> models.PointStruct:
    sparse = lexical.document_vector(text, avg_length)
    vectors: dict[str, object] = {
        DENSE: dense.tolist(),
        SPARSE: models.SparseVector(indices=sparse.indices, values=sparse.values),
    }
    if image is not None:
        vectors[IMAGE] = image.astype(np.float32).tolist()
    return models.PointStruct(id=point_id(asset_id), vector=vectors, payload=payload)


def corpus_plan(artifacts: Path) -> tuple[Plan, float]:
    rows = read_jsonl(artifacts / "doc_texts.jsonl")
    dense = np.load(artifacts / "doc_dense.npy")
    texts_manifest = json.loads((artifacts / "texts_manifest.json").read_text(encoding="utf-8"))
    if dense.shape[0] != len(rows) or texts_manifest["assets"] != len(rows):
        raise SystemExit("doc_dense.npy and doc_texts.jsonl disagree")

    images = None
    failed: set[str] = set()
    if (artifacts / "img_siglip2.npy").exists():
        images = np.load(artifacts / "img_siglip2.npy")
        img_manifest = json.loads((artifacts / "img_manifest.json").read_text(encoding="utf-8"))
        order = hashlib.sha256("\n".join(r["asset_id"] for r in rows).encode()).hexdigest()
        if order != img_manifest["asset_order_sha256"]:
            raise SystemExit("img_siglip2.npy order mismatch")
        failed = {item["asset_id"] for item in img_manifest["failures"]}

    graph = json.loads((artifacts / "graph.json").read_text(encoding="utf-8"))
    review_path = artifacts / "identity_review.json"
    if not review_path.exists():
        review_path = (
            ROOT / "services/api/src/visualseek_api/application/products-v1-identity-review.json"
        )
    review = EntityReview.load(graph, review_path.read_bytes()) if review_path.exists() else None

    cat_path = ROOT / "graph/entity_categories.json"
    if not cat_path.exists():
        cat_path = artifacts / "entity_categories.json"
    categories = json.loads(cat_path.read_text(encoding="utf-8")) if cat_path.exists() else {}
    labels = categories.get("entities", {})

    # The value the API uses for uploads and qdrant_sync_changes.py for changed rows.
    index = json.loads((artifacts / "index_manifest.json").read_text(encoding="utf-8"))
    avg_length = float(index["avg_doc_tokens"])

    def build(position: int) -> models.PointStruct:
        row = rows[position]
        entity_ids = row.get("entity_ids") or []
        infos = [
            labels[e]
            for e in (review.canonical(e) if review else e for e in entity_ids)
            if e in labels
        ]
        payload = {
            "asset_id": row["asset_id"],
            "entity_ids": entity_ids,
            "brand_ids": row.get("brand_ids") or [],
            "image_path": row.get("image_path"),
            "domain": row.get("domain"),
            "page_url": row.get("page_url"),
            "page_title": row.get("page_title"),
            "categories": sorted({i["category"] for i in infos if i.get("category")}),
            "category_l1s": sorted({i["category_l1"] for i in infos if i.get("category_l1")}),
            "market_tiers": sorted(
                {
                    i["market_tier"]
                    for i in infos
                    if i.get("category_l1") == "fashion" and i.get("market_tier")
                }
            ),
            "taxonomy_sha256": categories.get("taxonomy_sha256"),
            "graph_fingerprint": texts_manifest["graph_fingerprint"],
            "doc_texts_sha256": texts_manifest["doc_texts_sha256"],
        }
        has_image = images is not None and row["asset_id"] not in failed
        return make_point(
            row["asset_id"],
            row["doc_text"],
            avg_length,
            dense[position],
            images[position] if has_image else None,
            payload,
        )

    plan = {str(point_id(row["asset_id"])): lambda i=i: build(i) for i, row in enumerate(rows)}
    return plan, avg_length


def upload_plan(admin_data: Path, avg_length: float) -> Plan:
    """Images added in /admin: they are in no corpus file, only in the upload log."""
    latest = {row["asset_id"]: row for row in read_jsonl(admin_data / "uploads.jsonl")}
    active = {a: row for a, row in latest.items() if row["op"] != "delete"}
    missing = [a for a in active if not (admin_data / "vectors" / f"{a}.npz").is_file()]
    if missing:
        raise SystemExit(f"{len(missing)} uploads have no saved vectors, e.g. {missing[0]}")

    def build(row: dict) -> models.PointStruct:
        saved = np.load(admin_data / "vectors" / f"{row['asset_id']}.npz")
        return make_point(
            row["asset_id"],
            row["doc_text"],
            avg_length,
            saved["doc"],
            saved["img"],
            row["payload"],
        )

    return {str(point_id(a)): lambda row=row: build(row) for a, row in active.items()}


def remote_ids(client, collection: str) -> set[str]:
    ids: set[str] = set()
    offset = None
    while True:
        points, offset = client.scroll(
            collection, limit=5000, offset=offset, with_payload=False, with_vectors=False
        )
        ids.update(str(p.id) for p in points)
        if offset is None:
            return ids


def create_collection(client, collection: str) -> None:
    client.create_collection(
        collection_name=collection,
        vectors_config={
            DENSE: models.VectorParams(
                size=DIM,
                distance=models.Distance.COSINE,
                on_disk=True,
                hnsw_config=models.HnswConfigDiff(on_disk=True),
            ),
            IMAGE: models.VectorParams(
                size=IMAGE_DIM,
                distance=models.Distance.COSINE,
                datatype=models.Datatype.FLOAT16,
                on_disk=True,
                hnsw_config=models.HnswConfigDiff(on_disk=True),
            ),
        },
        sparse_vectors_config={
            SPARSE: models.SparseVectorParams(
                modifier=models.Modifier.IDF,
                index=models.SparseIndexParams(on_disk=True),
            )
        },
        on_disk_payload=True,
    )
    for key in PAYLOAD_INDEXES:
        client.create_payload_index(collection, key, field_schema=models.PayloadSchemaType.KEYWORD)


def main() -> None:
    load_env(ROOT / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=os.environ.get("QDRANT_URL", ""))
    parser.add_argument("--api-key", default=os.environ.get("QDRANT_API_KEY", ""))
    parser.add_argument(
        "--artifacts", type=Path, default=ROOT / "data/processed/products-v1/search"
    )
    parser.add_argument(
        "--admin-data",
        type=Path,
        default=ROOT / os.environ.get("ADMIN_DATA_DIR", "data/admin"),
    )
    parser.add_argument("--collection", default=COLLECTION)
    parser.add_argument("--batch-size", type=int, default=128)
    parser.add_argument("--dry-run", action="store_true", help="Report, write nothing")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--overwrite", action="store_true", help="Write every local point again")
    mode.add_argument("--recreate", action="store_true", help="Drop the collection first")
    parser.add_argument(
        "--allow-loss",
        action="store_true",
        help="Let --recreate delete remote points that no local file has",
    )
    args = parser.parse_args()
    if not args.url:
        raise SystemExit("Set QDRANT_URL in .env or pass --url.")

    corpus, avg_length = corpus_plan(args.artifacts)
    uploads = upload_plan(args.admin_data, avg_length)
    plan = {**corpus, **uploads}
    print(f"Local: {len(corpus)} corpus points + {len(uploads)} admin uploads")

    client = connect(args.url, args.api_key, timeout=90)
    exists = client.collection_exists(args.collection)
    present = remote_ids(client, args.collection) if exists else set()
    unknown = present - set(plan)
    missing = [pid for pid in plan if pid not in present]
    print(
        f"Remote: {len(present)} points; missing {len(missing)}; "
        f"not in local files {len(unknown)}"
    )

    if args.recreate and unknown and not args.allow_loss:
        raise SystemExit(
            f"--recreate would delete {len(unknown)} points that the local files cannot restore. "
            "Pass --allow-loss only if that is intended."
        )
    targets = list(plan) if args.recreate or args.overwrite else missing
    if args.dry_run:
        print(f"Dry run: would upload {len(targets)} points.")
        return

    if args.recreate and exists:
        print(f"Dropping collection {args.collection}...")
        client.delete_collection(args.collection)
        exists = False
    if not exists:
        create_collection(client, args.collection)
    if not targets:
        print("Nothing to upload (--overwrite rewrites existing points).")
        return

    started = time.perf_counter()
    print(f"Uploading {len(targets)} points to {args.url} ...")
    for start in range(0, len(targets), args.batch_size):
        points = [plan[pid]() for pid in targets[start : start + args.batch_size]]
        for attempt in range(5):
            try:
                client.upsert(args.collection, points=points, wait=True)
                break
            except Exception as err:
                if attempt == 4:
                    raise
                print(f"  retry batch at {start} ({err})...", flush=True)
                time.sleep(2**attempt)
        done = start + len(points)
        if (start // args.batch_size) % 15 == 0 or done == len(targets):
            print(f"  {done}/{len(targets)} ({time.perf_counter() - started:.1f}s)", flush=True)

    left = set(plan) - remote_ids(client, args.collection)
    if left:
        raise SystemExit(f"{len(left)} local points are still missing on the remote.")
    count = client.count(args.collection, exact=True).count
    print(f"Done. Remote has {count} points; every local point is there.")


if __name__ == "__main__":
    main()
