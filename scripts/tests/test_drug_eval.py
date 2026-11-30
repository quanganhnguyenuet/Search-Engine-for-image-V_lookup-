import importlib.util
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # pydantic resolves postponed annotations here
    spec.loader.exec_module(module)
    return module


judge = load("drug_judge_server")
score = load("evaluate_drug")
bench = load("bench_drug_vs_general")

POOL = {"qid": "d01", "entities": [{"entity_id": "a"}, {"entity_id": "b"}]}


def test_every_product_needs_a_grade_unless_the_query_is_bad() -> None:
    partial = judge.Judgment(qid="d01", grades={"a": "right"})
    assert judge.validate(partial, POOL) == "1 product(s) of the query are not graded"
    assert judge.validate(judge.Judgment(qid="d01", grades={}, flag="bad_query"), POOL) is None
    full = judge.Judgment(qid="d01", grades={"a": "right", "b": "wrong_use", "old": "partial"})
    assert judge.validate(full, POOL) is None


def test_the_page_never_learns_which_configuration_found_a_product() -> None:
    query = {"qid": "d01", "kind": "condition", "query": "thuốc ho", "expect": "x"}
    row = {**POOL, "runs": {"general_old": ["a"]}, "outcome": {"general_old": {}}}

    shown = judge.blind(query, row, None)

    assert set(shown) == {"qid", "kind", "query", "expect", "entities", "judgment"}
    assert sorted(e["entity_id"] for e in shown["entities"]) == ["a", "b"]


def test_graded_scores_count_what_is_shown() -> None:
    grades = {"a": "right", "b": "wrong_use", "c": "partial", "d": "right"}

    result = score.graded_scores(["a", "b", "c"], grades)

    assert result["right"] == 1 and result["precision"] == 1 / 3
    assert result["wrong_use"] == 1 / 3
    assert 0 < result["ndcg"] < 1  # "d" was graded right and is missing
    assert score.graded_scores([], grades) == {
        "right": 0.0,
        "precision": 0.0,
        "wrong_use": 0.0,
        "ndcg": 0.0,
    }
    assert score.graded_scores(["b"], {"b": "irrelevant"})["ndcg"] is None


def test_a_missing_product_is_clean_only_when_nothing_is_presented_as_a_match() -> None:
    assert score.empty_scores({"empty": False, "direct": []}) == {"clean": 1.0}
    assert score.empty_scores({"empty": False, "direct": ["a"]}) == {"clean": 0.0}
    assert score.empty_scores({"empty": False}) == {"clean": 0.0}  # general search
    assert score.empty_scores({"empty": True}) == {"clean": 1.0}


def test_the_report_scores_each_kind_its_own_way() -> None:
    queries = [
        {"qid": "d01", "kind": "condition"},
        {"qid": "d02", "kind": "condition"},
        {"qid": "d27", "kind": "name"},
        {"qid": "d45", "kind": "no_answer"},
    ]
    entities = [{"entity_id": "a"}, {"entity_id": "b"}]
    pool = {
        q["qid"]: {
            "runs": {"old": ["b", "a"], "new": ["a"]},
            "outcome": {"old": {"empty": False}, "new": {"empty": False, "direct": []}},
            "entities": entities,
        }
        for q in queries
    }
    judgments = {"d01": {"grades": {"a": "right", "b": "wrong_use"}}}

    report = score.evaluate(queries, pool, judgments, {"Nexium": "a"})

    assert report["not_graded"] == ["d02"]
    new, old = report["configs"]["new"], report["configs"]["old"]
    assert (old["graded"]["precision"], new["graded"]["precision"]) == (0.5, 1.0)
    assert (old["expected_product"]["hit@1"], new["expected_product"]["hit@1"]) == (0.0, 1.0)
    assert (old["no_answer"]["clean"], new["no_answer"]["clean"]) == (0.0, 1.0)
    assert report["new minus old"]["wrong_use"][0] == -0.5


def test_bench_scores_keep_new_cards_as_lower_bound_and_separate_warned_wrong_use() -> None:
    grades = {"a": "right", "b": "wrong_use", "c": "right"}

    scored = bench.score_with_coverage(["a", "b", "unseen"], grades, cautioned={"b"})

    assert scored["shown"] == 3.0 and scored["ungraded"] == 1.0
    assert scored["right"] == 1.0
    assert scored["precision"] == 1 / 3
    assert scored["precision_judged"] == 0.5
    assert scored["recall@10"] == 0.5
    assert scored["recall_uncapped"] == 0.5
    assert scored["wrong_use"] == 1 / 3
    assert scored["wrong_use_unwarned"] == 0.0
    assert bench.score_with_coverage(["b"], {"b": "wrong_use"})["recall@10"] is None

    big_pool = {f"r{i}": "right" for i in range(15)}
    capped = bench.score_with_coverage([f"r{i}" for i in range(8)], big_pool)
    assert capped["recall@10"] == 0.8  # min(|Rel|=15, 10) == 10
    assert capped["recall_uncapped"] == 8 / 15


def test_bench_contamination_and_dedup_expose_non_medicine_and_duplicate_slots() -> None:
    labels = {
        "m1": {"category": "drug.oral"},
        "s1": {"category": "drug.supplement"},
        "v1": {"category": "drug.veterinary"},
        "c1": {"category": "beauty.skincare"},
    }
    contam = bench.contamination_stats(["m1", "s1", "v1", "c1"], labels)
    assert contam["medicine"] == 1.0
    assert contam["supplement"] == 1.0
    assert contam["veterinary"] == 1.0
    assert contam["non_drug"] == 1.0
    assert contam["medicine_share"] == 0.25
    assert bench.contamination_stats([], labels)["medicine_share"] is None

    hits = [{"entity_ids": ["m1"]}, {"entity_ids": ["m1"]}, {"entity_ids": ["s1"]}]
    dedup = bench.dedup_stats(hits, lambda x: x)
    assert dedup["image_slots"] == 3.0
    assert dedup["unique_products"] == 2.0
    assert dedup["duplicate_slots"] == 1.0

