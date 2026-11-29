"""Remove from graph/entity_categories.json the shared purpose labels that earlier bucket rules
added and the current PURPOSE_RULES no longer do.

The build writes the buckets into the file (graph_apply.clean_enrichment), so changing a rule
alone leaves the old ones behind. A label is removed only when the product's source did not
write it and its other labels no longer put the product in that bucket. Nothing is added, and
a label a model or an admin wrote stays, right or wrong: that is a data fix for /admin.

  python scripts/prune_purpose_buckets.py            # report only
  python scripts/prune_purpose_buckets.py --write
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages" / "retrieval" / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from visualseek_retrieval.enrichment import PURPOSE_RULES, purpose_buckets, slug_id  # noqa: E402
from visualseek_retrieval.text import surface  # noqa: E402

CATEGORIES = ROOT / "graph/entity_categories.json"
# The copy the offline evaluation scripts load; admin_release keeps it equal to the tracked file.
SEARCH_COPY = ROOT / "data/processed/products-v1/search/entity_categories.json"
BUCKETS = frozenset(name for name, _ in PURPOSE_RULES)


def stale_buckets(stored: list[str], written: set[str]) -> list[str]:
    """The bucket labels of ``stored`` to remove. ``written``: the labels the product's source
    gave it, in surface form."""
    free = [label for label in stored if label not in BUCKETS]
    justified = set(purpose_buckets(free))
    return [
        label
        for label in stored
        if label in BUCKETS and surface(label) not in written and label not in justified
    ]


def prune(document: dict, raw: dict[str, dict]) -> list[tuple[str, str]]:
    """Edit ``document`` in place; returns (entity id, removed label) pairs. An entity with no
    raw record is left alone: there is no telling who wrote its labels."""
    removed: list[tuple[str, str]] = []
    gone: set[tuple[str, str]] = set()
    for entity_id, entry in document["entities"].items():
        source = raw.get(entity_id)
        if source is None:
            continue
        written = {surface(t) for t in source.get("treats") or []}
        stale = stale_buckets(entry.get("treats") or [], written)
        if not stale:
            continue
        entry["treats"] = [label for label in entry["treats"] if label not in stale]
        for label in stale:
            removed.append((entity_id, label))
            gone.add((entity_id, slug_id("purpose", label)))
    document["edges"] = [
        edge
        for edge in document["edges"]
        if not (edge["rel"] == "TREATS" and (edge["src"], edge["dst"]) in gone)
    ]
    used = {edge["dst"] for edge in document["edges"]}
    document["purposes"] = {k: v for k, v in document["purposes"].items() if k in used}
    if "coverage" in document:
        document["coverage"]["with_treats"] = sum(
            bool(e.get("treats")) for e in document["entities"].values()
        )
    return removed


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()

    import graph_apply

    document = json.loads(CATEGORIES.read_text(encoding="utf-8"))
    removed = prune(document, graph_apply.load_enrichment())
    drugs = [
        (document["entities"][e]["name"], label)
        for e, label in removed
        if (document["entities"][e].get("category") or "").startswith("drug.")
    ]
    print(f"removed {len(removed)} bucket labels, {len(drugs)} of them on drugs")
    for label, count in Counter(label for _, label in removed).most_common():
        print(f"  {label}: {count}")
    for name, label in sorted(drugs, key=lambda row: (row[1], row[0])):
        print(f"    {label:<16} {name}")
    if args.write:
        # The format graph_apply and admin_release write, so the diff shows only the changes.
        text = json.dumps(document, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
        for path in (CATEGORIES, SEARCH_COPY):
            if path == CATEGORIES or path.exists():
                path.write_text(text, encoding="utf-8", newline="\n")
                print(f"wrote {path}")


if __name__ == "__main__":
    main()
