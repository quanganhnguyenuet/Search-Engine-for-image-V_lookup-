import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from prune_purpose_buckets import prune  # noqa: E402


def document(**treats: list[str]) -> dict:
    slug = {
        "giảm đau": "purpose:giam-dau",
        "gây mê": "purpose:gay-me",
        "giảm đau hạ sốt": "purpose:giam-dau-ha-sot",
        "an thần": "purpose:an-than",
        "rối loạn lo âu": "purpose:roi-loan-lo-au",
    }
    return {
        "entities": {
            e: {"category": "drug.oral", "treats": labels} for e, labels in treats.items()
        },
        "edges": [
            {"src": e, "rel": "TREATS", "dst": slug[label]}
            for e, labels in treats.items()
            for label in labels
        ],
        "purposes": {slug[label]: label for labels in treats.values() for label in labels},
        "coverage": {"with_treats": len(treats)},
    }


def test_only_a_bucket_the_code_derived_is_removed() -> None:
    doc = document(
        opioid=["giảm đau", "gây mê", "giảm đau hạ sốt"],
        benzo=["rối loạn lo âu", "an thần"],
    )
    raw = {
        "opioid": {"treats": ["giảm đau", "gây mê"]},
        "benzo": {"treats": ["rối loạn lo âu", "an thần"]},  # the source wrote it itself
    }

    removed = prune(doc, raw)

    assert removed == [("opioid", "giảm đau hạ sốt")]
    assert doc["entities"]["opioid"]["treats"] == ["giảm đau", "gây mê"]
    assert doc["entities"]["benzo"]["treats"] == ["rối loạn lo âu", "an thần"]
    assert "purpose:giam-dau-ha-sot" not in doc["purposes"]
    assert [e["dst"] for e in doc["edges"] if e["src"] == "opioid"] == [
        "purpose:giam-dau",
        "purpose:gay-me",
    ]


def test_a_product_with_no_source_record_is_left_alone() -> None:
    doc = document(unknown=["giảm đau", "giảm đau hạ sốt"])

    assert prune(doc, {}) == []
    assert doc["entities"]["unknown"]["treats"] == ["giảm đau", "giảm đau hạ sốt"]
