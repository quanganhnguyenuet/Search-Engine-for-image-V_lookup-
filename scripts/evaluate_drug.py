"""Scores of eval/drug-v2 for each configuration of scripts/build_eval_drug.py.

Graded queries (grades from scripts/drug_judge_server.py), over the products shown (up to 10):
  right       products graded right, as a count: lists differ in length
  precision   the share of the shown products graded right
  wrong_use   the share graded "sai công dụng": irrelevant and likely to be taken as usable
  ndcg        right = 2, partly = 1; the ideal ranking comes from all graded products
Automatic queries need no grading:
  name, box_text   one expected product: hit@1 and hit@10
  no_answer        the catalogue has no such product: "clean" when nothing is presented as a
                   match (no result, or for the drug section only "close, not matched" cards)

drug-v2 is a development set: report numbers measured after a ranking change as dev scores.

  python scripts/evaluate_drug.py [--out report.json]
"""

from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SET = "drug-v2"
POOL = ROOT / "data/processed/products-v1/eval" / SET / "pool.jsonl"
GRAPH = ROOT / "data/processed/products-v1/search/graph.json"
EXPECTED_KINDS = ("name", "box_text")
EMPTY_KINDS = ("no_answer",)
GAIN = {"right": 2, "partial": 1, "irrelevant": 0, "wrong_use": 0}
# The product each name or box-text query asks for, by its catalogue name.
EXPECTED = {
    "d27": "Nexium",
    "d28": "Colflox 0.3% Pharmedic",
    "d29": "Telfast HD 180 (Fexofenadin)",
    "d30": "Glycomet-500",
    "d31": "Acigmentin 625",
    "d37": "A.T Arginin",
    "d38": "Alphagan P",
    "d39": "Acyclovir 200",
}


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def judged(query: dict) -> bool:
    return query["kind"] not in (*EXPECTED_KINDS, *EMPTY_KINDS)


def dcg(gains: list[int]) -> float:
    return sum(g / math.log2(i + 2) for i, g in enumerate(gains))


def graded_scores(run: list[str], grades: dict[str, str]) -> dict:
    shown = [grades[e] for e in run]
    ideal = dcg(sorted((GAIN[g] for g in grades.values()), reverse=True)[:10])
    return {
        "right": float(shown.count("right")),
        "precision": shown.count("right") / len(shown) if shown else 0.0,
        "wrong_use": shown.count("wrong_use") / len(shown) if shown else 0.0,
        # A query nobody can answer from this pool has no ideal ranking: it is left out.
        "ndcg": dcg([GAIN[g] for g in shown]) / ideal if ideal else None,
    }


def expected_scores(run: list[str], target: str) -> dict:
    return {"hit@1": float(run[:1] == [target]), "hit@10": float(target in run)}


def empty_scores(outcome: dict) -> dict:
    presented = outcome.get("direct")
    return {"clean": float(outcome["empty"] if presented is None else not presented)}


def mean(rows: list[dict]) -> dict:
    out: dict = {"queries": len(rows)}
    for key in rows[0]:
        values = [r[key] for r in rows if r[key] is not None]
        out[key] = round(float(np.mean(values)), 3) if values else None
    return out


def paired(a: list[float], b: list[float], seed: int = 0) -> list[float]:
    """Mean of b - a with its bootstrap 95 % interval, over the same queries."""
    diff = np.array(b) - np.array(a)
    boot = np.random.default_rng(seed).choice(diff, (4000, len(diff))).mean(1)
    return [round(float(x), 3) for x in (diff.mean(), *np.quantile(boot, [0.025, 0.975]))]


def evaluate(queries: list[dict], pool: dict, judgments: dict, ids: dict[str, str]) -> dict:
    configs = list(next(iter(pool.values()))["runs"])
    per_query: dict[str, dict[str, dict]] = {c: {} for c in configs}
    missing, flagged = [], []
    for query in queries:
        qid, row = query["qid"], pool[query["qid"]]
        if judged(query):
            judgment = judgments.get(qid)
            if judgment and judgment.get("flag") == "bad_query":
                flagged.append(qid)
                continue
            grades = (judgment or {}).get("grades") or {}
            if not {e["entity_id"] for e in row["entities"]} <= set(grades):
                missing.append(qid)
                continue
        for config in configs:
            run = row["runs"][config]
            if judged(query):
                scores = graded_scores(run, grades)
            elif query["kind"] in EXPECTED_KINDS:
                scores = expected_scores(run, ids[EXPECTED[qid]])
            else:
                scores = empty_scores(row["outcome"][config])
            per_query[config][qid] = scores

    kinds = {q["qid"]: q["kind"] for q in queries}
    report: dict = {"not_graded": missing, "bad_query": flagged, "configs": {}}
    for config, rows in per_query.items():
        groups: dict[str, list] = defaultdict(list)
        for qid, scores in rows.items():
            kind = kinds[qid]
            if kind in EXPECTED_KINDS:
                groups["expected_product"].append(scores)
            elif kind in EMPTY_KINDS:
                groups["no_answer"].append(scores)
            else:
                groups["graded"].append(scores)
                groups[f"graded:{kind}"].append(scores)
        report["configs"][config] = {name: mean(values) for name, values in sorted(groups.items())}

    graded = [q["qid"] for q in queries if judged(q) and q["qid"] in per_query[configs[0]]]
    if graded and len(configs) == 2:
        first, second = configs
        differences = {}
        for metric in ("right", "precision", "wrong_use", "ndcg"):
            # nDCG has no value where no product is relevant; that holds for both sides.
            qids = [q for q in graded if per_query[first][q][metric] is not None]
            if qids:
                differences[metric] = paired(
                    [per_query[first][q][metric] for q in qids],
                    [per_query[second][q][metric] for q in qids],
                )
        report[f"{second} minus {first}"] = differences
    return report


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--pool", type=Path, default=POOL)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    queries = read_jsonl(ROOT / "eval" / SET / "queries.jsonl")
    pool = {row["qid"]: row for row in read_jsonl(args.pool)}
    judgments = {r["qid"]: r for r in read_jsonl(ROOT / "eval" / SET / "judgments.jsonl")}
    ids = {e["name"]: e["id"] for e in json.loads(GRAPH.read_text(encoding="utf-8"))["entities"]}
    report = evaluate(queries, pool, judgments, ids)
    text = json.dumps(report, ensure_ascii=False, indent=1)
    print(text)
    if args.out:
        args.out.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
