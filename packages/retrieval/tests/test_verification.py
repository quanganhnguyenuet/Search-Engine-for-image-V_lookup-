import json

import pytest

from visualseek_retrieval.verification import (
    NO_ANSWER,
    apply_verdicts,
    claims_of,
    match_rows,
    parse_reply,
    tally,
    verdicts_of,
)

LABEL = {"category": "drug.oral", "product_type": "Thuốc giảm đau", "market_tier": "x"}
ENRICH = {
    "brand": "Sanofi",
    "origin": "",
    "treats": ["giảm đau", "ung thư"],
    "ingredients": ["Paracetamol"],
    "fits": [],
    "form_factor": "viên nén",
    "model": "9router:cx/test",
}


def decide(claims: list[dict], by_value: dict, fixes: dict | None = None) -> dict:
    return {
        c["id"]: {
            "verdict": by_value.get(c["value"], "confirmed"),
            "reason": "",
            "fix": (fixes or {}).get(c["value"], ""),
        }
        for c in claims
    }


def test_every_non_empty_value_is_one_claim() -> None:
    claims = claims_of(LABEL, ENRICH)

    assert [(c["id"], c["field"], c["value"]) for c in claims] == [
        ("c1", "category", "drug.oral"),
        ("c2", "product_type", "Thuốc giảm đau"),
        ("c3", "brand", "Sanofi"),
        ("c4", "form_factor", "viên nén"),
        ("c5", "treats", "giảm đau"),
        ("c6", "treats", "ung thư"),
        ("c7", "ingredients", "Paracetamol"),
    ]
    assert [c["field"] for c in claims_of(LABEL, None)] == ["category", "product_type"]


def test_a_relation_enters_the_graph_only_when_confirmed() -> None:
    claims = claims_of(LABEL, ENRICH)
    verdicts = decide(claims, {"ung thư": "rejected", "Sanofi": "unsure"})

    label, enrich, checks = apply_verdicts(LABEL, ENRICH, claims, verdicts, ["drug.oral"])

    assert (enrich["brand"], enrich["treats"], enrich["ingredients"]) == (
        "",
        ["giảm đau"],
        ["Paracetamol"],
    )
    assert enrich["form_factor"] == "viên nén"
    assert label == LABEL
    assert {c["value"]: c["outcome"] for c in checks if c["outcome"] != "kept"} == {
        "Sanofi": "held",
        "ung thư": "removed",
    }
    assert ENRICH["treats"] == ["giảm đau", "ung thư"]  # the input is not changed
    assert tally(checks) == {
        "claims": 7,
        "confirmed": 5,
        "rejected": 1,
        "unsure": 1,
        "corrected": 0,
        "flagged": 0,
    }


def test_a_claim_left_out_is_unsure() -> None:
    claims = claims_of(LABEL, ENRICH)
    verdicts = decide(claims, {})
    del verdicts["c7"]

    _, enrich, checks = apply_verdicts(LABEL, ENRICH, claims, verdicts, [])

    assert enrich["ingredients"] == []
    assert (checks[-1]["verdict"], checks[-1]["reason"]) == ("unsure", NO_ANSWER)


@pytest.mark.parametrize(
    ("verdict", "fix", "category", "outcome"),
    [
        ("rejected", "drug.topical", "drug.topical", "corrected"),
        ("rejected", "not.a.category", "drug.oral", "flagged"),
        ("rejected", "", "drug.oral", "flagged"),
        ("unsure", "drug.topical", "drug.oral", "flagged"),
    ],
)
def test_the_category_stays_or_takes_a_valid_fix(verdict, fix, category, outcome) -> None:
    claims = claims_of(LABEL, None)
    verdicts = decide(claims, {"drug.oral": verdict}, {"drug.oral": fix})

    label, enrich, checks = apply_verdicts(
        LABEL, None, claims, verdicts, ["drug.oral", "drug.topical"]
    )

    assert (label["category"], checks[0]["outcome"], enrich) == (category, outcome, None)


def test_replies_are_read_with_a_code_fence_prose_or_keyed_objects() -> None:
    row = {"key": "e1", "verdicts": [{"id": "c1", "verdict": "confirmed"}]}
    fence = "`" * 3

    assert parse_reply(f"{fence}json\n{json.dumps({'results': [row]})}\n{fence}") == [row]
    assert parse_reply('Note {not json} then {"results": []}') == []
    assert parse_reply('{"e2": {"verdicts": []}}') == [{"verdicts": [], "key": "e2"}]
    with pytest.raises(ValueError):
        parse_reply("no answer")


def test_rows_match_by_key_or_by_a_unique_name_never_by_position() -> None:
    names = {"e1": "Bánh pía", "e2": "Bánh ít", "e3": "Bánh ít"}
    rows = [{"key": "banh pia"}, {"key": "Bánh ít"}, {"key": "?"}, {"key": "e2"}]

    matched = match_rows(rows, names)

    assert matched == {"e1": rows[0], "e2": rows[3]}


def test_a_reply_that_answers_under_half_the_claims_is_no_review() -> None:
    claims = claims_of(LABEL, ENRICH)

    def row(n: int, verdict: str = " Confirmed ") -> dict:
        return {"verdicts": [{"id": f"c{i}", "verdict": verdict} for i in range(1, n + 1)]}

    assert verdicts_of(row(3), claims) is None
    assert verdicts_of(row(7, "yes"), claims) is None
    assert verdicts_of({"verdicts": "all fine"}, claims) is None
    assert len(verdicts_of(row(4), claims)) == 4
    assert verdicts_of(row(4), claims)["c1"]["verdict"] == "confirmed"
