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
