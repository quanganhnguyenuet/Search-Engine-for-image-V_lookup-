"""Pool the results of eval/drug-v2 for grading, one entry per product.

  general_old    the general search as it was before supplements got their own section: top 10
                 images, read as the distinct products they show.
  drug_medicine  the medicine section of the drug search: 10 product cards.

Both run on the same data. Queries run offline with the API stopped (models on CPU), against
the Qdrant in .env. Images uploaded in /admin are not added to the visual-fusion matrix here,
unlike in the API; the drug section does not use fusion.

  python scripts/build_eval_drug.py            # all configurations
  python scripts/evaluate_drug.py              # after grading on scripts/drug_judge_server.py
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages" / "retrieval" / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

SET = "drug-v2"
SEARCH = ROOT / "data/processed/products-v1/search"
UPLOADS = ROOT / "data/admin/uploads.jsonl"
POOL = ROOT / "data/processed/products-v1/eval" / SET / "pool.jsonl"
SHOWN = 10
CONFIGS = ("general_old", "drug_medicine")


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def asset_table() -> dict[str, dict]:
    """asset_id -> what the judge sees of an image: where it is, its page and its text."""
    out = {
        row["asset_id"]: {
            "image_path": row["image_path"],
            "upload": False,
            "text": row.get("doc_text"),
            "page_url": row.get("page_url"),
            "domain": row.get("domain"),
        }
        for row in read_jsonl(SEARCH / "doc_texts.jsonl")
    }
    latest = {row["asset_id"]: row for row in read_jsonl(UPLOADS)}
    for asset_id, row in latest.items():
        if row["op"] != "delete" and "file" in row:
            payload = row.get("payload") or {}
            out[asset_id] = {
                "image_path": row["file"],
                "upload": True,
                "text": row.get("doc_text"),
                "page_url": payload.get("page_url"),
                "domain": payload.get("domain"),
            }
    return out


def distinct_products(hits: list[dict], canonical) -> list[str]:
    """The products of an image ranking, in the order they first appear."""
    seen: dict[str, None] = {}
    for hit in hits:
        for entity_id in hit["entity_ids"]:
            seen.setdefault(canonical(entity_id))
    return list(seen)[:SHOWN]


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--out", type=Path, default=POOL)
    args = parser.parse_args()

    from evaluate_category import build_pipeline, load_env

    from visualseek_retrieval.drug_search import drug_cards, drug_scope
    from visualseek_retrieval.encoder import TextEncoder
    from visualseek_retrieval.pipeline import Settings
    from visualseek_retrieval.qdrant_store import connect

    load_env()
    queries = read_jsonl(ROOT / "eval" / SET / "queries.jsonl")
    labels = json.loads((SEARCH / "entity_categories.json").read_text(encoding="utf-8"))["entities"]
    assets = asset_table()
    encoder = TextEncoder(device="cpu")
    client = connect(os.environ["QDRANT_URL"], os.environ.get("QDRANT_API_KEY"), timeout=60)
    old = build_pipeline(
        dataclasses.replace(Settings(), condition_supplements=True), encoder, client
    )
    new = build_pipeline(Settings(), encoder, client)
    review = new.review
    names = {e["id"]: e["name"] for e in new.graph["entities"]}
    scope = drug_scope(labels, "medicine") & new.entities.keys()

    rows = []
    for query in queries:
        runs: dict[str, list[str]] = {}
        images: dict[str, dict[str, None]] = {}
        outcome: dict[str, dict] = {}

        response = old.search(query["query"])
        runs["general_old"] = distinct_products(response["results"], review.canonical)
        for hit in response["results"]:
            for entity_id in hit["entity_ids"]:
                canonical = review.canonical(entity_id)
                images.setdefault(canonical, {}).setdefault(hit["asset_id"])
        outcome["general_old"] = {
            "status": response["trace"]["status"],
            "empty": not response["results"],
        }

        response = new.search(query["query"], scope=scope)
        cards = drug_cards(new, response, labels, scope, limit=SHOWN)
        runs["drug_medicine"] = [card["entity_id"] for card in cards]
        for card in cards:
            for asset_id in card["asset_ids"]:
                images.setdefault(card["entity_id"], {}).setdefault(asset_id)
        outcome["drug_medicine"] = {
            "status": response["trace"]["status"],
            "empty": not cards,
            # What the page presents as matching the query; the rest is "close, not matched".
            "direct": [c["entity_id"] for c in cards if c["reason"] != "content"],
        }

        shown = list(dict.fromkeys(e for config in CONFIGS for e in runs[config]))
        entities = [
            {
                "entity_id": entity_id,
                "name": names.get(entity_id, entity_id),
                "supplement": (labels.get(entity_id) or {}).get("category") == "drug.supplement",
                "assets": [
                    {"asset_id": a, **assets[a]} for a in list(images[entity_id])[:3] if a in assets
                ],
            }
            for entity_id in shown
        ]
        rows.append({"qid": query["qid"], "runs": runs, "outcome": outcome, "entities": entities})
        print(query["qid"], len(entities), "products", flush=True)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
    )
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
