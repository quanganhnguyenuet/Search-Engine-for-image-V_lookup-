"""Text search: when to rank by text alone and when to fuse in the image vectors, and the
out-of-scope gate. Chosen on dev sets, checked once on held-out sets.

Sets (dev | test):
  silver      silver-v1.1: named, brand, multi-intent, multi-hop; no_answer must be rejected
  descriptive eval/descriptive-v1, human grades (nDCG@10; an unjudged image counts as 0)
  generic     a bare product type as the query; every product whose type label or name holds
              the phrase is relevant (dev: dev products; test: types the three-mode benchmark
              did not use). Labels favour the text channel: read it beside the other sets
  category    eval/category-v1 (dev only), precision@10 by taxonomy category
  hops        eval/hops-v1 (dev only), human grades per product
  oos         eval/oos-v1 (dev only), searches that are not about goods

``collect`` runs every query once per variant (text only, and fusion at several weights of the
text score) and records the signals a routing rule could use, so rules are compared offline
by ``analyse``. Loads both models: stop the API first. Read only.

  python scripts/tune_text_search.py collect --split dev --out <dev.json>
  python scripts/tune_text_search.py analyse <dev.json>
  python scripts/tune_text_search.py sweep --out <sweep.json>
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import math
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
for extra in ("scripts", "packages/retrieval/src", "services/api/src"):
    sys.path.insert(0, str(ROOT / extra))

import evaluate_hops  # noqa: E402
import evaluate_v2  # noqa: E402
from evaluate_image_search import half  # noqa: E402
from tune_fusion import judged_at_10, load_eval, ndcg_at_10, paired_bootstrap  # noqa: E402

from visualseek_retrieval.fusion import has_visual_attribute  # noqa: E402
from visualseek_retrieval.text import normalize, surface  # noqa: E402

DATA = ROOT / "data/processed/products-v1/eval"
ALPHAS = (0.1, 0.3, 0.5, 0.7, 0.9)
GENERIC_QUERIES = 300
K = 10


def jsonl(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def cached(encode):
    """One model call per distinct text: every variant encodes the same queries again."""
    store: dict[str, np.ndarray] = {}

    def run(texts, *args, **kwargs):
        for text in texts:
            if text not in store:
                store[text] = encode([text], *args, **kwargs)[0]
        return np.stack([store[text] for text in texts])

    return run


# ---- phrase relevance ----------------------------------------------------------------------
def words_of(text: str, accented: bool) -> list[str]:
    return (surface(text) if accented else normalize(text)).split()


def holds(words: list[str], phrase: list[str]) -> bool:
    size = len(phrase)
    return any(words[i : i + size] == phrase for i in range(len(words) - size + 1))


class Catalogue:
    def __init__(self, service) -> None:
        self.pipeline = service.pipeline
        self.labels = service.categories["entities"]
        blocked = frozenset(self.pipeline.review.blocked_assets)
        self.owners = {
            a: frozenset(service._entities_of(a, blocked)) for a in self.pipeline.fusion.asset_ids
        }
        self.assets: dict[str, set[str]] = defaultdict(set)
        for asset_id, entity_ids in self.owners.items():
            for entity_id in entity_ids:
                self.assets[entity_id].add(asset_id)

    def products_of_kind(self, query: str) -> set[str]:
        """Products whose type label or name holds the phrase, as written."""
        accented = surface(query) != normalize(query)
        phrase = words_of(query, accented)
        found = set()
        for entity_id in self.assets:
            if entity_id not in self.pipeline.entities:
                continue
            label = (self.labels.get(entity_id) or {}).get("product_type") or ""
            name = self.pipeline.entities[entity_id]["name"]
            if holds(words_of(label, accented), phrase) or holds(words_of(name, accented), phrase):
                found.add(entity_id)
        return found


def binary_metrics(ranked: list[str], relevant: set[str]) -> dict:
    ok = [a in relevant for a in ranked[:K]]
    ideal = min(K, len(relevant))
    idcg = sum(1 / math.log2(i + 2) for i in range(ideal))
    return {
        "recall10": sum(ok) / ideal if ideal else 0.0,
        "ndcg10": sum(1 / math.log2(i + 2) for i, good in enumerate(ok) if good) / idcg
        if idcg
        else 0.0,
    }


# ---- sets ------------------------------------------------------------------------------------
def silver_set(split: str, catalogue: Catalogue) -> list[dict]:
    out = []
    for row in jsonl(DATA / f"silver-v1.1/{split}.jsonl"):

        def score(body, ids, row=row):
            if row["type"] == "no_answer":
                return {"rejected": float(body["out_of_scope"])}
            r10 = list(dict.fromkeys(ids))[:K]
            return {
                "recall10": evaluate_v2.recall_at_10(row, r10),
                "ndcg10": evaluate_v2.ndcg_at_10(row, r10),
                "false_rejection": float(body["out_of_scope"]),
            }

        out.append(
            {"set": "silver", "id": row["query_id"], "kind": row["type"], "query": row["query"],
             "score": score}
        )  # fmt: skip
    return out


def descriptive_set(split: str, catalogue: Catalogue) -> list[dict]:
    queries, _ = load_eval()
    out = []
    for q in (q for q in queries if q["split"] == split):

        def score(body, ids, q=q):
            return {
                "ndcg10": ndcg_at_10(ids, q["grades"]),
                "p10": sum(q["grades"].get(a, 0) == 2 for a in ids[:K]) / K,
                "judged10": judged_at_10(ids, q["grades"]) if ids else 0.0,
            }

        out.append(
            {"set": "descriptive", "id": q["qid"], "kind": q["kind"], "query": q["query"],
             "score": score}
        )  # fmt: skip
    return out


def generic_set(split: str, catalogue: Catalogue) -> list[dict]:
    used = set()
    if split == "test":
        run = DATA / "runs/modes-2026-11-30/run-test.queries.jsonl"
        used = {normalize(q["texts"]["type"]) for q in jsonl(run)}
    types: dict[str, str] = {}
    for entity_id in sorted(catalogue.assets):
        label = ((catalogue.labels.get(entity_id) or {}).get("product_type") or "").strip()
        if label and half(entity_id) == split and len(catalogue.assets[entity_id]) >= 2:
            if normalize(label) not in used:
                types.setdefault(normalize(label), label)
    picked = sorted(types.values())
    random.Random(31 if split == "dev" else 37).shuffle(picked)
    out = []
    for number, query in enumerate(picked[:GENERIC_QUERIES]):
        relevant = set()
        for entity_id in catalogue.products_of_kind(query):
            relevant |= catalogue.assets[entity_id]
        if not relevant:
            continue

        def score(body, ids, relevant=relevant):
            return {**binary_metrics(ids, relevant), "empty": float(not ids)}

        out.append(
            {"set": "generic", "id": f"g{number:04d}", "kind": "type", "query": query,
             "score": score}
        )  # fmt: skip
    return out


def category_set(split: str, catalogue: Catalogue) -> list[dict]:
    if split != "dev":
        return []
    payloads = catalogue.pipeline.payloads
    out = []
    for name, file in (("single", "queries.jsonl"), ("multi", "multi.jsonl")):
        for row in jsonl(ROOT / "eval/category-v1" / file):

            def score(body, ids, row=row, name=name):
                seen = [payloads.get(a) or {} for a in ids[:K]]
                if name == "multi":
                    share = K // len(row["intents"])
                    per = [
                        sum(bool(set(p.get("categories") or []) & set(want)) for p in seen)
                        for want in row["intents"]
                    ]
                    return {"balanced10": float(np.mean([min(n, share) / share for n in per]))}
                tiers = set(row["tiers"] or [])
                good = [
                    bool(set(p.get("categories") or []) & set(row["categories"]))
                    and (not tiers or bool(set(p.get("market_tiers") or []) & tiers))
                    for p in seen
                ]
                return {"p10": sum(good) / K}

            out.append(
                {"set": f"category-{name}", "id": row["id"], "kind": row["kind"],
                 "query": row["query"], "score": score}
            )  # fmt: skip
    return out


def hops_set(split: str, catalogue: Catalogue) -> list[dict]:
    if split != "dev":
        return []
    judged = {r["qid"]: r["grades"] for r in jsonl(ROOT / "eval/hops-v1/judgments.jsonl")}
    review = catalogue.pipeline.review
    out = []
    for row in jsonl(ROOT / "eval/hops-v1/queries.jsonl"):
        grades = {review.canonical(e): g for e, g in judged.get(row["qid"], {}).items()}
        if not grades:
            continue

        def image_grade(asset_id, grades):
            best, parts = 0, set()
            for entity_id in catalogue.owners.get(asset_id, ()):
                grade = grades.get(entity_id)
                if grade:
                    best = max(best, grade["grade"])
                    if grade["grade"] == 2 and grade.get("intent") is not None:
                        parts.add(grade["intent"])
            return best, parts

        graded_assets = {a for e in grades for a in catalogue.assets.get(e, ())}
        every = {a: image_grade(a, grades) for a in graded_assets}

        def score(body, ids, row=row, grades=grades, every=every):
            graded = {**every, **{a: image_grade(a, grades) for a in ids[:K]}}
            return evaluate_hops.score(row, ids, graded)

        out.append(
            {"set": f"hops-{row['kind']}", "id": row["qid"], "kind": row["kind"],
             "query": row["query"], "score": score}
        )  # fmt: skip
    return out


def oos_set(split: str, catalogue: Catalogue) -> list[dict]:
    if split != "dev":
        return []

    def score(body, ids):
        return {"rejected": float(body["out_of_scope"] or not ids)}

    return [
        {"set": "oos", "id": r["id"], "kind": "oos", "query": r["query"], "score": score}
        for r in jsonl(ROOT / "eval/oos-v1/dev.jsonl")
    ]


SETS = (silver_set, descriptive_set, generic_set, category_set, hops_set, oos_set)


# ---- running the pipeline ------------------------------------------------------------------
# The behaviour before 30/11: the gate on entity names alone, and every eligible query fused.
OLD = {"scope_by_name": False, "fusion_agreement": 0.0}
# Variants a routing rule picks from: the new gate, and fusion never or always.
ALWAYS = {"scope_by_name": True, "fusion_agreement": 0.0}


class Runner:
    def __init__(self, split: str) -> None:
        from benchmark_modes import load_service

        self.service = load_service()
        pipeline = self.service.pipeline
        pipeline.encoder.encode = cached(pipeline.encoder.encode)
        pipeline.image_encoder.encode = cached(pipeline.image_encoder.encode)
        self.pipeline = pipeline
        self.catalogue = Catalogue(self.service)
        self.queries = [q for build in SETS for q in build(split, self.catalogue)]

    def run(self, query: str, settings: dict, fusion: dict | None = None) -> dict:
        """One search with some settings changed; with none, the code as it is served."""
        pipeline = self.pipeline
        before = pipeline.settings, pipeline.fusion.settings
        pipeline.settings = dataclasses.replace(before[0], **settings)
        pipeline.fusion.settings = dataclasses.replace(before[1], **(fusion or {}))
        try:
            return self.service.executor.submit(pipeline.search, query).result()
        finally:
            pipeline.settings, pipeline.fusion.settings = before


def scored(query: dict, body: dict) -> dict:
    ids = [hit["asset_id"] for hit in body["results"]]
    return {"ids": ids, "score": query["score"](body, ids)}


# ---- collect -------------------------------------------------------------------------------
def collect(args: argparse.Namespace) -> None:
    runner = Runner(args.split)
    pipeline, queries = runner.pipeline, runner.queries
    rows = []
    started = time.perf_counter()
    for count, q in enumerate(queries, 1):
        variants = {"text": runner.run(q["query"], {**ALWAYS, "visual_fusion": False})}
        for alpha in ALPHAS:
            variants[f"a{alpha}"] = runner.run(
                q["query"], ALWAYS, {"alpha_attribute": alpha, "alpha_plain": alpha}
            )
        old_gate = runner.run(q["query"], {**OLD, "visual_fusion": False})
        served = runner.run(q["query"], {})
        text_ids = [hit["asset_id"] for hit in variants["text"]["results"]]
        clip = pipeline.image_encoder.encode([q["query"]])[0]
        look = pipeline.fusion.img_top(clip, K)
        text_kinds = {
            c for a in text_ids for c in (pipeline.payloads.get(a) or {}).get("categories") or []
        }
        agree = float(
            np.mean(
                [
                    bool(text_kinds & set((pipeline.payloads.get(a) or {}).get("categories") or []))
                    for a in look
                ]
            )
        )
        row = {
            "set": q["set"],
            "id": q["id"],
            "kind": q["kind"],
            "query": q["query"],
            "features": {
                "eligible": variants["a0.1"]["trace"]["channels"]["img"] == "ready",
                "attribute": has_visual_attribute(q["query"]),
                "names_goods": pipeline.names_goods(q["query"]),
                "agree": round(agree, 2),
                "clip_max": round(float((pipeline.fusion.img @ clip).max()), 4),
            },
            "old_gate_rejects": old_gate["out_of_scope"],
            "new_gate_rejects": variants["text"]["out_of_scope"],
            "variants": {name: scored(q, body) for name, body in variants.items()},
            "served": scored(q, served),
            "served_fused": served["trace"]["channels"]["img"] == "ready",
            "empty_score": q["score"]({"out_of_scope": True}, []),
        }
        rows.append(row)
        if count % 100 == 0:
            print(f"{count}/{len(queries)} {time.perf_counter() - started:.0f}s", flush=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {len(rows)} queries -> {args.out}")


# ---- analyse -------------------------------------------------------------------------------
# (set, metric): what each routing rule is scored on.
PRIMARY = (
    ("descriptive", "ndcg10"),
    ("generic", "recall10"),
    ("generic", "ndcg10"),
    ("category-single", "p10"),
    ("category-multi", "balanced10"),
    ("silver", "recall10"),
    ("hops-multi_hop", "p10"),
    ("hops-multi_intent", "balanced10"),
)


def fused(alpha: float) -> str:
    return f"a{alpha}"


def current(row: dict) -> dict:
    """What the pipeline served before: the old gate, and fusion at 0.1 for every eligible query."""
    if row["old_gate_rejects"]:
        return row["empty_score"]
    return row["variants"]["a0.1"]["score"]


def rules() -> dict:
    """name -> (row -> variant name). A query fusion does not apply to is the same in all."""
    out = {"never fuse": lambda row: "text"}
    for alpha in ALPHAS:
        out[f"always fuse a={alpha}"] = lambda row, a=alpha: fused(a)
    for look in ALPHAS:
        out[f"attribute: fuse a={look}, else text"] = lambda row, a=look: (
            fused(a) if row["features"]["attribute"] else "text"
        )
    for plain in ALPHAS[1:]:
        out[f"attribute a=0.1, else a={plain}"] = lambda row, p=plain: fused(
            0.1 if row["features"]["attribute"] else p
        )
    for plain in ALPHAS:
        out[f"attribute or not a goods name: a=0.1 (plain a={plain}), else text"] = (
            lambda row, p=plain: (
                fused(0.1)
                if row["features"]["attribute"]
                else ("text" if row["features"]["names_goods"] else fused(p))
            )
        )
    for threshold in (0.3, 0.5, 0.7, 0.8, 0.9, 1.0):
        for plain in (0.1, 0.3, 0.5):
            out[f"attribute a=0.1, else agree>={threshold} a={plain}, else text"] = (
                lambda row, t=threshold, p=plain: (
                    fused(0.1)
                    if row["features"]["attribute"]
                    else (fused(p) if row["features"]["agree"] >= t else "text")
                )
            )
    return out


def table(rows: list[dict], pick) -> dict:
    """(set, metric) -> per-query values of a rule, in row order."""
    values: dict[tuple, list[float]] = defaultdict(list)
    for row in rows:
        score = pick(row)
        for key, value in score.items():
            if value is not None:
                values[row["set"], key].append(value)
    return values


def by_rule(rows: list[dict], rule) -> dict:
    def pick(row):
        if row["new_gate_rejects"]:
            return row["empty_score"]
        return row["variants"][rule(row)]["score"]

    return table(rows, pick)


def analyse(args: argparse.Namespace) -> None:
    rows = json.loads(args.path.read_text(encoding="utf-8"))
    base = table(rows, current)
    keys = [k for k in PRIMARY if k in base]
    print("== gate: share rejected (old -> with scope_by_name)")
    for name in sorted({r["set"] for r in rows}):
        for off_topic in (True, False):
            some = [
                r
                for r in rows
                if r["set"] == name and (r["kind"] in ("no_answer", "oos")) == off_topic
            ]
            if some:
                old = np.mean([r["old_gate_rejects"] for r in some])
                new = np.mean([r["new_gate_rejects"] for r in some])
                label = "off-topic" if off_topic else "in scope"
                print(f"  {name:18s} {label:9s} n={len(some):3d}  {old:.3f} -> {new:.3f}")
    results = {}
    for name, rule in rules().items():
        values = by_rule(rows, rule)
        entry = {}
        for key in keys:
            diffs = [a - b for a, b in zip(values[key], base[key], strict=True)]
            entry["/".join(key)] = {
                "mean": float(np.mean(values[key])),
                "delta": float(np.mean(diffs)),
                "ci95": paired_bootstrap(diffs, n=2000),
            }
        # equal weight per set metric, so that the 300 generic queries do not decide alone
        entry["average_delta"] = float(np.mean([entry["/".join(k)]["delta"] for k in keys]))
        entry["worst_delta"] = float(min(entry["/".join(k)]["delta"] for k in keys))
        entry["significant_losses"] = [
            "/".join(k) for k in keys if entry["/".join(k)]["ci95"][1] < 0
        ]
        results[name] = entry
    print("\n== current (old gate, fusion a=0.1 whenever eligible)")
    for key in keys:
        print(f"  {'/'.join(key):28s} {np.mean(base[key]):.4f}  (n={len(base[key])})")
    order = sorted(
        results, key=lambda n: (len(results[n]["significant_losses"]), -results[n]["average_delta"])
    )
    print("\n== rules (new gate), fewest significant losses first, then mean delta over the sets")
    short = ["desc", "gen-R", "gen-nD", "cat", "catM", "silver", "hop", "hopMI"]
    print(f"  {'rule':66s} avg     worst  " + " ".join(f"{s:>7s}" for s in short[: len(keys)]))
    for name in order[: args.top]:
        r = results[name]
        cells = " ".join(f"{r['/'.join(k)]['delta']:+7.3f}" for k in keys)
        totals = f"{r['average_delta']:+.4f} {r['worst_delta']:+.3f}"
        print(f"  {name:66s} {totals} {cells}  {r['significant_losses']}")
    print("\n== served (the code as it is) against current (old behaviour)")
    served = table(rows, lambda row: row["served"]["score"])
    report = compare(served, base, [*keys, *(g for g in GUARDS if g in base)])
    for name, r in report.items():
        change = f"{r['before']:.4f} -> {r['after']:.4f}  {r['delta']:+.4f} CI95 {r['ci95']}"
        print(f"  {name:28s} {change}  wins {r['wins']} losses {r['losses']}")
    print(
        f"  fusion eligible: {sum(r['features']['eligible'] for r in rows)} queries; "
        f"fused now: {sum(r['served_fused'] for r in rows)}, of {len(rows)}"
    )
    if args.out:
        results["served"] = report
        args.out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")


def compare(after: dict, before: dict, keys: list[tuple]) -> dict:
    out = {}
    for key in keys:
        diffs = [a - b for a, b in zip(after[key], before[key], strict=True)]
        out["/".join(key)] = {
            "before": float(np.mean(before[key])),
            "after": float(np.mean(after[key])),
            "delta": float(np.mean(diffs)),
            "ci95": paired_bootstrap(diffs, n=2000),
            "wins": sum(d > 1e-9 for d in diffs),
            "losses": sum(d < -1e-9 for d in diffs),
        }
    return out


# ---- sweep ---------------------------------------------------------------------------------
# One parameter at a time on top of the served settings: name -> (settings, fusion settings).
SWEEP: dict[str, tuple[dict, dict]] = {
    **{f"w_category={v}": ({"w_category": v, "w_tier": v}, {}) for v in (0.0, 0.1, 0.3, 0.5)},
    **{f"lexicon_min_share={v}": ({"lexicon_min_share": v}, {}) for v in (0.05, 0.3, 0.5)},
    **{f"knn_min_share={v}": ({"knn_min_share": v}, {}) for v in (0.45, 0.75)},
    **{f"knn_min_sim={v}": ({"knn_min_sim": v}, {}) for v in (0.4, 0.55)},
    **{f"depth={v}": ({"depth": v}, {}) for v in (50, 200)},
    "category_prefetch=on": ({"category_prefetch": True}, {}),
    **{f"out_of_scope_max={v}": ({"out_of_scope_max": v}, {}) for v in (0.44, 0.52)},
    **{f"dense_seed_min={v}": ({"dense_seed_min": v}, {}) for v in (0.75, 0.85)},
    **{f"dense_seed_margin={v}": ({"dense_seed_margin": v}, {}) for v in (0.01, 0.05)},
    **{f"min_group_size={v}": ({"min_group_size": v}, {}) for v in (1, 3)},
    "graph boosts x0.5": ({"w_seed": 0.5, "w_hop": 0.25, "w_anchor": 1.0}, {}),
    "graph boosts x2": ({"w_seed": 2.0, "w_hop": 1.0, "w_anchor": 4.0}, {}),
    **{f"fusion text_candidates={v}": ({}, {"text_candidates": v}) for v in (25, 100, 200)},
    **{f"fusion img_candidates={v}": ({}, {"img_candidates": v}) for v in (10, 50, 100)},
}
# May never drop: the share of searches about nothing in the catalogue that are rejected.
GUARDS = (("silver", "rejected"), ("oos", "rejected"))
# Adopt a change only if no metric is significantly worse, no guard is lower, the mean delta
# over the set metrics reaches this and at least one metric is significantly better.
MIN_GAIN = 0.005


def sweep(args: argparse.Namespace) -> None:
    runner = Runner("dev")

    def measure(settings: dict, fusion: dict) -> dict:
        rows = [
            {"set": q["set"], "served": scored(q, runner.run(q["query"], settings, fusion))}
            for q in runner.queries
        ]
        return table(rows, lambda row: row["served"]["score"])

    base = measure({}, {})
    keys = [k for k in PRIMARY if k in base]
    results = {}
    for name, (settings, fusion) in SWEEP.items():
        report = compare(measure(settings, fusion), base, [*keys, *GUARDS])
        primary = {"/".join(k): report["/".join(k)] for k in keys}
        entry = {
            "metrics": report,
            "average_delta": float(np.mean([r["delta"] for r in primary.values()])),
            "losses": [k for k, r in primary.items() if r["ci95"][1] < 0],
            "gains": [k for k, r in primary.items() if r["ci95"][0] > 0],
            "guard_drop": ["/".join(k) for k in GUARDS if report["/".join(k)]["delta"] < -1e-9],
        }
        entry["adopt"] = bool(
            not entry["losses"]
            and not entry["guard_drop"]
            and entry["gains"]
            and entry["average_delta"] >= MIN_GAIN
        )
        results[name] = entry
        print(
            f"{name:28s} avg {entry['average_delta']:+.4f}  gains {entry['gains']}  "
            f"losses {entry['losses']}  guards {entry['guard_drop']}"
            f"{'  <- adopt' if entry['adopt'] else ''}",
            flush=True,
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("collect")
    p.add_argument("--split", choices=("dev", "test"), default="dev")
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(func=collect)
    p = sub.add_parser("sweep", help="one parameter at a time on the dev sets")
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(func=sweep)
    p = sub.add_parser("analyse")
    p.add_argument("path", type=Path)
    p.add_argument("--top", type=int, default=25)
    p.add_argument("--out", type=Path)
    p.set_defaults(func=analyse)
    args = parser.parse_args()
    if getattr(args, "out", None):
        args.out = args.out.resolve()  # load_service changes the working directory
    args.func(args)


if __name__ == "__main__":
    main()
