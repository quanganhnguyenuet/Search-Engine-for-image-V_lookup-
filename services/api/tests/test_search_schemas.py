from visualseek_api.schemas.drugs import DrugSearchResponse
from visualseek_api.schemas.search import SearchTrace


def test_the_response_models_keep_what_the_pages_must_warn_about() -> None:
    without = {"ingredients": ["Paracetamol"], "verified": True, "unlisted": 2}
    trace = SearchTrace(
        version=1,
        relation=None,
        cue=None,
        mode=None,
        origins=[],
        values=[],
        targets=[],
        excluded=[],
        brand_filter=None,
        unsupported_cues=[],
        status="no_target",
        channels={},
        negation={"cue": "trừ", "applied": True, "reason": None, "unapplied": ["kẹo dừa"]},
        without=without,
    ).model_dump()
    assert trace["negation"]["unapplied"] == ["kẹo dừa"]
    assert trace["without"] == without

    drugs = DrugSearchResponse(
        query="q",
        section="medicine",
        drugs=[],
        relation=None,
        matched=[],
        audience=[],
        fuzzy_name=False,
        outside_scope=[],
        out_of_scope=False,
        no_target=True,
        clarification=None,
        timings={},
        without=without,
    ).model_dump()
    assert drugs["without"] == without
