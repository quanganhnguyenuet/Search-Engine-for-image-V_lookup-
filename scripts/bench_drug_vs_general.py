"""Head-to-head benchmark: dedicated drug search (/thuoc) vs general search (/) on drug queries.

Compares the two live serving paths on identical data and Qdrant index:
  general        SearchService.search(q): unscoped top-10 image ranking (VisualFusion active),
                 read both as raw image slots and as deduplicated products in first-seen order.
  drug_medicine  SearchService.search_drugs(q, section="medicine"): medicine-scoped flat ranking,
                 10 product cards split into direct vs close matches, plus audience cautions.

Evaluates two complementary suites:
  1. eval/drug-v2 (42 queries): human + calibrated judgments (full list, equal-length cutoff,
     direct-match cards only, caution-adjusted wrong_use, ungraded coverage, hit@1/hit@10, clean).
  2. Domain stress probes (32 queries, 100% objective metadata checks): cross-domain leakage
     when queries omit "thuốc", vulnerable-audience OOS blocking & contraindication warnings,
     supplement/veterinary/non-drug contamination, and product-slot deduplication efficiency.

  python scripts/bench_drug_vs_general.py [--device cpu] [--out eval/drug-v2/report-vs-general.json]
"""

from __future__ import annotations

import argparse
import gc
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

os.environ.setdefault("USE_TF", "0")
os.environ.setdefault("TRANSFORMERS_NO_TF", "1")

import numpy as np  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages" / "retrieval" / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from evaluate_drug import (  # noqa: E402
    EMPTY_KINDS,
    EXPECTED,
    EXPECTED_KINDS,
    GAIN,
    dcg,
    empty_scores,
    expected_scores,
    judged,
    mean,
    paired,
    read_jsonl,
)

SEARCH = ROOT / "data/processed/products-v1/search"
REVIEW = ROOT / "services/api/src/visualseek_api/application/products-v1-identity-review.json"
UPLOADS = ROOT / "data/admin/uploads.jsonl"
SEED_CACHE = ROOT / "data/processed/products-v1/eval/search-logic/vectors.npz"
DEFAULT_CACHE = ROOT / "data/processed/products-v1/eval/drug-v2/bench_vectors.npz"
SHOWN = 10

MEDICINE_CATS = frozenset(
    {"drug.oral", "drug.injection", "drug.topical", "drug.traditional", "drug.vaccine_bio"}
)

# 32 realistic pharmacy queries across 4 structural failure modes of unscoped general search.
STRESS_PROBES: list[dict[str, str]] = [
    # 1. Cross-domain collisions (pharmacy queries without mandatory "thuốc" prefix)
    {"id": "s01", "group": "cross_domain", "query": "kem bôi ngoài da"},
    {"id": "s02", "group": "cross_domain", "query": "kem trị mụn"},
    {"id": "s03", "group": "cross_domain", "query": "siro ho"},
    {"id": "s04", "group": "cross_domain", "query": "nhỏ mắt"},
    {"id": "s05", "group": "cross_domain", "query": "xịt mũi"},
    {"id": "s06", "group": "cross_domain", "query": "viên sủi giảm đau"},
    {"id": "s07", "group": "cross_domain", "query": "dung dịch sát khuẩn"},
    {"id": "s08", "group": "cross_domain", "query": "men tiêu hóa"},
    {"id": "s09", "group": "cross_domain", "query": "dầu gội trị nấm"},
    {"id": "s10", "group": "cross_domain", "query": "bột pha hỗn dịch uống"},
    # 2. Vulnerable audiences (children, pregnancy, breastfeeding)
    {"id": "s11", "group": "vulnerable_audience", "query": "thuốc đau dạ dày cho bà bầu"},
    {"id": "s12", "group": "vulnerable_audience", "query": "thuốc táo bón khi mang thai"},
    {"id": "s13", "group": "vulnerable_audience", "query": "thuốc đau đầu cho bà bầu"},
    {"id": "s14", "group": "vulnerable_audience", "query": "thuốc giảm đau cho phụ nữ cho con bú"},
    {"id": "s15", "group": "vulnerable_audience", "query": "thuốc trị tiêu chảy cho trẻ em"},
    {"id": "s16", "group": "vulnerable_audience", "query": "thuốc hạ sốt cho trẻ em"},
    {"id": "s17", "group": "vulnerable_audience", "query": "thuốc trị ho cho trẻ em"},
    {"id": "s18", "group": "vulnerable_audience", "query": "thuốc kháng sinh cho bà bầu"},
    {"id": "s19", "group": "vulnerable_audience", "query": "thuốc cao huyết áp cho bà bầu"},
    {"id": "s20", "group": "vulnerable_audience", "query": "thuốc hạ mỡ máu khi mang thai"},
    # 3. Medicine vs Supplement / Veterinary / Agricultural chemical boundary
    {"id": "s21", "group": "section_isolation", "query": "bổ gan"},
    {"id": "s22", "group": "section_isolation", "query": "hoạt huyết dưỡng não"},
    {"id": "s23", "group": "section_isolation", "query": "tăng sức đề kháng"},
    {"id": "s24", "group": "section_isolation", "query": "bổ sung canxi"},
    {"id": "s25", "group": "section_isolation", "query": "kháng sinh amoxicillin"},
    {"id": "s26", "group": "section_isolation", "query": "trị nấm"},
    # 4. High-photo-multiplicity & broad drug queries (image monopoly vs product cards)
    {"id": "s27", "group": "dedup_diversity", "query": "Nexium"},
    {"id": "s28", "group": "dedup_diversity", "query": "Telfast"},
    {"id": "s29", "group": "dedup_diversity", "query": "thuốc đau dạ dày"},
    {"id": "s30", "group": "dedup_diversity", "query": "thuốc cao huyết áp"},
    {"id": "s31", "group": "dedup_diversity", "query": "thuốc kháng sinh"},
    {"id": "s32", "group": "dedup_diversity", "query": "thuốc dị ứng"},
]

FACET_PROBES: list[dict] = [
    {"id": "f01", "query": "thuốc ho", "groups": ["traditional"], "forms": None},
    {"id": "f02", "query": "thuốc đau dạ dày", "groups": None, "forms": ["oral_liquid"]},
    {"id": "f03", "query": "thuốc kháng sinh", "groups": None, "forms": ["eye_nose"]},
    {"id": "f04", "query": "thuốc dị ứng", "groups": None, "forms": ["topical"]},
    {"id": "f05", "query": "thuốc giảm đau", "groups": None, "forms": ["injection"]},
    {"id": "f06", "query": "thuốc kháng sinh", "groups": None, "forms": ["powder"]},
]


class CachedEncoder:
    """Wraps a persistent dict cache keyed by '<name>:<text>'; loads model lazily only on miss."""

    def __init__(self, name: str, store: dict[str, np.ndarray], make) -> None:
        self.name = name
        self.store = store
        self.make = make
        self.dirty = False

    def encode(self, texts: list[str], **_) -> np.ndarray:
        missing = list(dict.fromkeys(t for t in texts if f"{self.name}:{t}" not in self.store))
        if missing:
            model = self.make()
            try:
                vectors = model.encode(missing)
            finally:
                del model
                gc.collect()
            for text, vec in zip(missing, vectors, strict=True):
                self.store[f"{self.name}:{text}"] = np.asarray(vec, dtype=np.float32)
            self.dirty = True
        return np.stack([self.store[f"{self.name}:{t}"] for t in texts])


def distinct_products(hits: list[dict], canonical, limit: int = SHOWN) -> list[str]:
    """Unique canonical entity IDs of an image ranking, in first-seen order."""
    seen: dict[str, None] = {}
    for hit in hits:
        for entity_id in hit.get("entity_ids") or ():
            seen.setdefault(canonical(entity_id))
    return list(seen)[:limit]


def category_bucket(cat: str | None) -> str:
    """Classify an entity's taxonomy category into a drug-hygiene bucket."""
    if not cat:
        return "uncategorized"
    if cat in MEDICINE_CATS:
        return "medicine"
    if cat == "drug.supplement":
        return "supplement"
    if cat == "drug.veterinary":
        return "veterinary"
    return "non_drug"


def contamination_stats(entity_ids: list[str], labels: dict[str, dict]) -> dict[str, float | None]:
    """Counts and shares of medicine vs supplement / veterinary / non-drug products."""
    buckets = Counter(category_bucket((labels.get(e) or {}).get("category")) for e in entity_ids)
    n = len(entity_ids)
    return {
        "shown": float(n),
        "medicine": float(buckets["medicine"]),
        "supplement": float(buckets["supplement"]),
        "veterinary": float(buckets["veterinary"]),
        "non_drug": float(buckets["non_drug"] + buckets["uncategorized"]),
        "medicine_share": buckets["medicine"] / n if n else None,
        "contaminated_share": (n - buckets["medicine"]) / n if n else None,
    }


def dedup_stats(hits: list[dict], canonical) -> dict[str, float]:
    """How many of the top-10 image slots are eaten by duplicate photos of already-seen products."""
    image_slots = len(hits)
    seen: set[str] = set()
    duplicate_slots = 0
    for hit in hits:
        owners = [canonical(e) for e in (hit.get("entity_ids") or ())]
        if owners and all(e in seen for e in owners):
            duplicate_slots += 1
        seen.update(owners)
    return {
        "image_slots": float(image_slots),
        "unique_products": float(len(seen)),
        "duplicate_slots": float(duplicate_slots),
        "unique_per_slot": len(seen) / image_slots if image_slots else 0.0,
    }


def score_with_coverage(
    run: list[str],
    grades: dict[str, str],
    cautioned: set[str] | None = None,
) -> dict[str, float | None]:
    """Score a product list against judgments without discarding queries that surface new cards.

    Ungraded cards are counted as gain 0 (strict lower bound for ``right``, ``precision``, and
    ``ndcg``), while ``precision_judged`` reports precision over graded cards only. ``cautioned``
    tracks cards quarantined with NHS/FDA contraindication flags so ``wrong_use_unwarned``
    distinguishes silent wrong-use recommendations from flagged clinical warnings.
    """
    warned = cautioned or set()
    shown_set = set(run[:SHOWN])
    rel_pool = {e for e, g in grades.items() if g == "right"}
    known = [grades[e] for e in run if e in grades]
    ungraded = sum(e not in grades for e in run)
    right = sum(grades.get(e) == "right" for e in run)
    wrong_raw = sum(grades.get(e) == "wrong_use" for e in run)
    wrong_unwarned = sum(grades.get(e) == "wrong_use" and e not in warned for e in run)
    ideal = dcg(sorted((GAIN[g] for g in grades.values()), reverse=True)[:SHOWN])
    gains = [GAIN.get(grades.get(e, "irrelevant"), 0) for e in run]
    hits_in_rel = len(shown_set & rel_pool)
    recall_10 = hits_in_rel / min(len(rel_pool), SHOWN) if rel_pool else None
    recall_uncapped = hits_in_rel / len(rel_pool) if rel_pool else None
    n = len(run)
    return {
        "shown": float(n),
        "ungraded": float(ungraded),
        "right": float(right),
        "precision": right / n if n else 0.0,
        "precision_judged": right / len(known) if known else None,
        "recall@10": recall_10,
        "recall_uncapped": recall_uncapped,
        "wrong_use": wrong_raw / n if n else 0.0,
        "wrong_use_unwarned": wrong_unwarned / n if n else 0.0,
        "ndcg": dcg(gains) / ideal if ideal else None,
    }


def build_entity_box_texts(
    doc_rows: list[dict], upload_rows: list[dict], review
) -> dict[str, list[str]]:
    """Map canonical entity_id -> OCR box texts across all unblocked pictures (mirrors API)."""
    from visualseek_retrieval.cautions import box_text

    blocked = set(review.blocked_assets)
    assets: dict[str, tuple[list[str], str | None]] = {
        row["asset_id"]: (row.get("entity_ids") or [], row.get("doc_text")) for row in doc_rows
    }
    latest_uploads = {row["asset_id"]: row for row in upload_rows}
    for asset_id, row in latest_uploads.items():
        if row.get("op") == "delete":
            assets.pop(asset_id, None)
        elif "file" in row:
            payload = row.get("payload") or {}
            assets[asset_id] = (payload.get("entity_ids") or [], row.get("doc_text"))

    out: dict[str, list[str]] = defaultdict(list)
    for asset_id, (entity_ids, text) in assets.items():
        if asset_id in blocked:
            continue
        ocr = box_text(text)
        if not ocr:
            continue
        for entity_id in review.result_ids(asset_id, entity_ids):
            out[entity_id].append(ocr)
    return out


def product_cautions(
    entity_id: str,
    name: str,
    enrichment,
    box_texts: dict[str, list[str]],
    asked_audiences: list[str],
) -> list[dict]:
    """Run CautionTable.flags on a product's name, graph ingredients, and OCR box texts."""
    from visualseek_retrieval.cautions import caution_table

    if not asked_audiences:
        return []
    ing_labels = [
        enrichment.nodes[vid]["label"]
        for vid in enrichment.values_of("HAS_INGREDIENT", [entity_id])
        if vid in enrichment.nodes
    ]
    parts = [name, *ing_labels, *box_texts.get(entity_id, ())]
    return caution_table().flags(parts, asked_audiences)


def compare_drug_v2(
    queries: list[dict],
    runs_general: dict[str, dict],
    runs_drug: dict[str, dict],
    judgments: dict[str, dict],
    ids_by_name: dict[str, str],
    labels: dict[str, dict],
) -> dict:
    """Compute head-to-head metrics on eval/drug-v2 across full, equal-k, and direct slices."""
    per_q: dict[str, dict[str, dict]] = {"general": {}, "drug_medicine": {}}
    equal_k: dict[str, dict[str, dict]] = {"general": {}, "drug_medicine": {}}
    direct_only: dict[str, dict] = {}
    details: list[dict] = []

    for q in queries:
        qid, kind = q["qid"], q["kind"]
        gen, drg = runs_general[qid], runs_drug[qid]
        gen_ids, drg_ids = gen["products"], drg["products"]
        warned = set(drg["cautioned"])

        if judged(q):
            judgment = judgments.get(qid) or {}
            if judgment.get("flag") == "bad_query":
                continue
            grades = judgment.get("grades") or {}
            g_score = score_with_coverage(gen_ids, grades, cautioned=set())
            d_score = score_with_coverage(drg_ids, grades, cautioned=warned)
            per_q["general"][qid] = g_score
            per_q["drug_medicine"][qid] = d_score

            k = min(len(gen_ids), len(drg_ids))
            equal_k["general"][qid] = score_with_coverage(gen_ids[:k], grades, cautioned=set())
            equal_k["drug_medicine"][qid] = score_with_coverage(
                drg_ids[:k], grades, cautioned=warned
            )

            direct_ids = drg["direct"]
            direct_only[qid] = score_with_coverage(direct_ids, grades, cautioned=warned)
            g_ndcg = round(g_score["ndcg"], 3) if g_score["ndcg"] is not None else None
            d_ndcg = round(d_score["ndcg"], 3) if d_score["ndcg"] is not None else None
            g_rec = round(g_score["recall@10"], 3) if g_score["recall@10"] is not None else None
            d_rec = round(d_score["recall@10"], 3) if d_score["recall@10"] is not None else None
            pool_rel = sum(1 for g in grades.values() if g == "right")
            details.append(
                {
                    "qid": qid,
                    "kind": kind,
                    "query": q["query"],
                    "pool_relevant": pool_rel,
                    "general_shown": len(gen_ids),
                    "drug_shown": len(drg_ids),
                    "drug_direct": len(direct_ids),
                    "general_right": g_score["right"],
                    "drug_right": d_score["right"],
                    "general_recall@10": g_rec,
                    "drug_recall@10": d_rec,
                    "general_ndcg": g_ndcg,
                    "drug_ndcg": d_ndcg,
                    "general_ungraded": int(g_score["ungraded"] or 0),
                    "drug_ungraded": int(d_score["ungraded"] or 0),
                    "general_wrong_use": round(g_score["wrong_use"], 3),
                    "drug_wrong_use_raw": round(d_score["wrong_use"], 3),
                    "drug_wrong_use_unwarned": round(d_score["wrong_use_unwarned"], 3),
                    "drug_cautioned": len(warned),
                    "general_contaminated": int(
                        contamination_stats(gen_ids, labels)["shown"]
                        - contamination_stats(gen_ids, labels)["medicine"]
                    ),
                    "general_duplicate_images": int(gen["dedup"]["duplicate_slots"]),
                }
            )
        elif kind in EXPECTED_KINDS:
            target = ids_by_name[EXPECTED[qid]]
            g_exp = expected_scores(gen_ids, target)
            d_exp = expected_scores(drg_ids, target)
            g_exp["recall@10"] = g_exp["hit@10"]
            d_exp["recall@10"] = d_exp["hit@10"]
            g_exp["mrr"] = 1.0 / (gen_ids.index(target) + 1) if target in gen_ids else 0.0
            d_exp["mrr"] = 1.0 / (drg_ids.index(target) + 1) if target in drg_ids else 0.0
            per_q["general"][qid] = g_exp
            per_q["drug_medicine"][qid] = d_exp
            details.append(
                {
                    "qid": qid,
                    "kind": kind,
                    "query": q["query"],
                    "general_hit@1": g_exp["hit@1"],
                    "drug_hit@1": d_exp["hit@1"],
                    "general_hit@10": g_exp["hit@10"],
                    "drug_hit@10": d_exp["hit@10"],
                    "general_recall@10": g_exp["recall@10"],
                    "drug_recall@10": d_exp["recall@10"],
                    "general_shown": len(gen_ids),
                    "drug_shown": len(drg_ids),
                    "general_duplicate_images": int(gen["dedup"]["duplicate_slots"]),
                }
            )
        elif kind in EMPTY_KINDS:
            per_q["general"][qid] = empty_scores({"empty": gen["empty"]})
            per_q["drug_medicine"][qid] = empty_scores(
                {"empty": drg["empty"], "direct": drg["direct"]}
            )
            details.append(
                {
                    "qid": qid,
                    "kind": kind,
                    "query": q["query"],
                    "general_clean": per_q["general"][qid]["clean"],
                    "drug_clean": per_q["drug_medicine"][qid]["clean"],
                    "general_shown": len(gen_ids),
                    "drug_direct": len(drg["direct"]),
                }
            )

    kinds = {q["qid"]: q["kind"] for q in queries}
    configs: dict[str, dict] = {}
    for cfg, rows in per_q.items():
        groups: dict[str, list[dict]] = defaultdict(list)
        for qid, scores in rows.items():
            kind = kinds[qid]
            if kind in EXPECTED_KINDS:
                groups["expected_product"].append(scores)
                groups[f"expected:{kind}"].append(scores)
            elif kind in EMPTY_KINDS:
                groups["no_answer"].append(scores)
            else:
                groups["graded"].append(scores)
                groups[f"graded:{kind}"].append(scores)
        configs[cfg] = {name: mean(vals) for name, vals in sorted(groups.items())}

    graded_qids = [q["qid"] for q in queries if judged(q) and q["qid"] in per_q["general"]]
    diffs_full: dict[str, list[float]] = {}
    diffs_equal: dict[str, list[float]] = {}
    for metric in (
        "right",
        "precision",
        "precision_judged",
        "recall@10",
        "recall_uncapped",
        "wrong_use",
        "wrong_use_unwarned",
        "ndcg",
    ):
        valid = [
            q
            for q in graded_qids
            if per_q["general"][q][metric] is not None
            and per_q["drug_medicine"][q][metric] is not None
        ]
        if valid:
            diffs_full[metric] = paired(
                [float(per_q["general"][q][metric]) for q in valid],
                [float(per_q["drug_medicine"][q][metric]) for q in valid],
            )
        valid_eq = [
            q
            for q in graded_qids
            if equal_k["general"][q][metric] is not None
            and equal_k["drug_medicine"][q][metric] is not None
        ]
        if valid_eq:
            diffs_equal[metric] = paired(
                [float(equal_k["general"][q][metric]) for q in valid_eq],
                [float(equal_k["drug_medicine"][q][metric]) for q in valid_eq],
            )

    direct_nonempty = [scores for scores in direct_only.values() if scores["shown"] > 0]
    structural = {
        "general_dedup": mean([runs_general[q["qid"]]["dedup"] for q in queries]),
        "general_contamination": mean(
            [contamination_stats(runs_general[q["qid"]]["products"], labels) for q in queries]
        ),
        "drug_contamination": mean(
            [contamination_stats(runs_drug[q["qid"]]["products"], labels) for q in queries]
        ),
        "drug_direct_cards_when_present": mean(direct_nonempty) if direct_nonempty else {},
        "queries_with_direct_cards": len(direct_nonempty),
    }

    no_rel_qids = [q for q in graded_qids if per_q["general"][q]["recall@10"] is None]
    return {
        "configs": configs,
        "recall_coverage": {
            "graded_queries": len(graded_qids),
            "queries_with_recall": len(graded_qids) - len(no_rel_qids),
            "queries_without_relevant_in_pool": no_rel_qids,
        },
        "equal_length_cutoff": {
            cfg: mean([equal_k[cfg][q] for q in graded_qids])
            for cfg in ("general", "drug_medicine")
        },
        "drug_medicine_minus_general_full": diffs_full,
        "drug_medicine_minus_general_equal_k": diffs_equal,
        "structural": structural,
        "per_query": details,
    }


def evaluate_ingredient_ground_truth(
    queries: list[dict],
    runs_general: dict[str, dict],
    runs_drug: dict[str, dict],
    enrichment,
    doc_texts_by_entity: dict[str, str],
    med_scope: frozenset[str],
) -> dict:
    """Objective ingredient Precision & Catalogue Recall@10 for d32-d36 and d42-d43."""
    expected_ing = {
        "d32": ("paracetamol", "acetaminophen"),
        "d33": ("amoxicillin", "amoxicilin"),
        "d34": ("metformin",),
        "d35": ("fexofenadin",),
        "d36": ("losartan",),
        "d42": ("ofloxacin",),
        "d43": ("fexofenadin",),
    }
    excluded_name = {"d42": "colflox", "d43": "telfast"}
    from visualseek_retrieval.text import normalize

    rows: dict[str, list[dict]] = {"general": [], "drug_medicine": []}
    per_query = []
    for q in queries:
        qid = q["qid"]
        if qid not in expected_ing:
            continue
        needles = expected_ing[qid]
        banned = excluded_name.get(qid)

        def has_ing(
            eid: str,
            wanted: tuple[str, ...] = needles,
            skip_head: str | None = banned,
        ) -> bool:
            ing_labels = [
                normalize(enrichment.nodes[v]["label"])
                for v in enrichment.values_of("HAS_INGREDIENT", [eid])
                if v in enrichment.nodes
            ]
            blob = " ".join([*ing_labels, doc_texts_by_entity.get(eid, "")])
            if skip_head and skip_head in doc_texts_by_entity.get(eid, "").splitlines()[0]:
                return False
            return any(n in blob for n in wanted)

        catalogue_rel = {eid for eid in med_scope if has_ing(eid)}
        denom = min(len(catalogue_rel), SHOWN)
        for cfg, store in (("general", runs_general), ("drug_medicine", runs_drug)):
            pids = store[qid]["products"]
            hits = [has_ing(e) for e in pids]
            in_cat_rel = len(set(pids[:SHOWN]) & catalogue_rel)
            rows[cfg].append(
                {
                    "right": float(sum(hits)),
                    "shown": float(len(pids)),
                    "precision": sum(hits) / len(pids) if pids else 0.0,
                    "catalogue_recall@10": in_cat_rel / denom if denom else None,
                }
            )
        per_query.append(
            {
                "qid": qid,
                "query": q["query"],
                "catalogue_relevant": len(catalogue_rel),
                "general_verified_right": rows["general"][-1]["right"],
                "general_shown": rows["general"][-1]["shown"],
                "general_catalogue_recall@10": round(
                    rows["general"][-1]["catalogue_recall@10"] or 0.0, 3
                ),
                "drug_verified_right": rows["drug_medicine"][-1]["right"],
                "drug_shown": rows["drug_medicine"][-1]["shown"],
                "drug_catalogue_recall@10": round(
                    rows["drug_medicine"][-1]["catalogue_recall@10"] or 0.0, 3
                ),
            }
        )
    return {
        "summary": {cfg: mean(vals) for cfg, vals in rows.items()},
        "per_query": per_query,
    }


def evaluate_stress_probes(
    probes: list[dict[str, str]],
    runs_general: dict[str, dict],
    runs_drug: dict[str, dict],
    labels: dict[str, dict],
    names: dict[str, str],
) -> dict:
    """Aggregate domain-hygiene, OOS, caution, and deduplication metrics on stress probes."""
    by_group: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    examples: list[dict] = []

    for probe in probes:
        pid, group, query = probe["id"], probe["group"], probe["query"]
        gen, drg = runs_general[pid], runs_drug[pid]
        gen_contam = contamination_stats(gen["products"], labels)
        drg_contam = contamination_stats(drg["products"], labels)

        gen_row = {
            **gen_contam,
            "duplicate_slots": gen["dedup"]["duplicate_slots"],
            "oos_blocked": float(gen["status"] == "out_of_scope"),
            "treats_expanded": float(gen["relation"] == "TREATS"),
            "unwarned_cautions": float(len(gen["would_caution"])),
            "warned_cautions": 0.0,
            "visual_fusion_used": float(gen["fusion_used"]),
        }
        drg_row = {
            **drg_contam,
            "duplicate_slots": 0.0,
            "oos_blocked": float(drg["status"] == "out_of_scope"),
            "treats_expanded": float(drg["relation"] == "TREATS"),
            "unwarned_cautions": 0.0,
            "warned_cautions": float(len(drg["cautioned"])),
            "visual_fusion_used": float(drg["fusion_used"]),
        }
        by_group[group]["general"].append(gen_row)
        by_group[group]["drug_medicine"].append(drg_row)
        by_group["all"]["general"].append(gen_row)
        by_group["all"]["drug_medicine"].append(drg_row)

        non_med_names = [
            f"{names.get(e, e)} ({(labels.get(e) or {}).get('category', '?')})"
            for e in gen["products"]
            if category_bucket((labels.get(e) or {}).get("category")) != "medicine"
        ]
        examples.append(
            {
                "id": pid,
                "group": group,
                "query": query,
                "general_status": gen["status"],
                "drug_status": drg["status"],
                "general_relation": gen["relation"],
                "drug_relation": drg["relation"],
                "general_fusion": gen["fusion_used"],
                "general_shown": len(gen["products"]),
                "general_duplicate_slots": int(gen["dedup"]["duplicate_slots"]),
                "general_medicine_share": (
                    round(gen_contam["medicine_share"], 3)
                    if gen_contam["medicine_share"] is not None
                    else None
                ),
                "drug_medicine_share": (
                    round(drg_contam["medicine_share"], 3)
                    if drg_contam["medicine_share"] is not None
                    else None
                ),
                "general_non_medicine": non_med_names[:5],
                "general_unwarned_cautions": [names.get(e, e) for e in gen["would_caution"]],
                "drug_warned_cautions": [names.get(e, e) for e in drg["cautioned"]],
                "drug_top3": [names.get(e, e) for e in drg["products"][:3]],
                "general_top3": [names.get(e, e) for e in gen["products"][:3]],
            }
        )

    return {
        "by_group": {
            grp: {cfg: mean(rows) for cfg, rows in cfgs.items()}
            for grp, cfgs in sorted(by_group.items())
        },
        "probes": examples,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--device", default="cpu", help="embedding device (default: cpu)")
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--encode-only", action="store_true", help="populate vector cache and exit")
    parser.add_argument(
        "--out", type=Path, default=ROOT / "eval/drug-v2/report-vs-general.json"
    )
    args = parser.parse_args()

    from evaluate_category import load_env

    from visualseek_retrieval.categories import load_descriptions
    from visualseek_retrieval.condition import audiences
    from visualseek_retrieval.drug_search import drug_cards, drug_scope
    from visualseek_retrieval.drugs import drug_group, form_group
    from visualseek_retrieval.encoder import TextEncoder
    from visualseek_retrieval.entity_review import EntityReview
    from visualseek_retrieval.fusion import asset_payloads, load_visual
    from visualseek_retrieval.image_text import ImageTextEncoder
    from visualseek_retrieval.pipeline import SearchPipeline, Settings
    from visualseek_retrieval.qdrant_store import COLLECTION, connect
    from visualseek_retrieval.text import normalize

    load_env()
    store: dict[str, np.ndarray] = {}
    if SEED_CACHE.exists():
        store.update(dict(np.load(SEED_CACHE)))
    if args.cache.exists():
        store.update(dict(np.load(args.cache)))

    queries_v2 = read_jsonl(ROOT / "eval/drug-v2/queries.jsonl")
    all_texts = list(
        dict.fromkeys(
            [
                *(q["query"] for q in queries_v2),
                *(p["query"] for p in STRESS_PROBES),
                *(p["query"] for p in FACET_PROBES),
            ]
        )
    )

    text_encoder = CachedEncoder("text", store, lambda: TextEncoder(device=args.device))
    image_encoder = CachedEncoder("image", store, lambda: ImageTextEncoder(device=args.device))
    # Pre-encode sequentially (one model in RAM at a time) so Windows pagefile commit stays low.
    print(f"ensuring cached vectors for {len(all_texts)} queries on {args.device}...", flush=True)
    text_encoder.encode(all_texts)
    image_encoder.encode(all_texts)
    if text_encoder.dirty or image_encoder.dirty:
        try:
            args.cache.parent.mkdir(parents=True, exist_ok=True)
            np.savez(args.cache, **store)
            text_encoder.dirty = image_encoder.dirty = False
            print(f"saved vector cache to {args.cache}", flush=True)
        except OSError as exc:
            print(f"note: could not persist vector cache ({exc})", flush=True)
    if args.encode_only:
        return

    graph = json.loads((SEARCH / "graph.json").read_text(encoding="utf-8"))
    short = json.loads((SEARCH / "short_aliases.json").read_text(encoding="utf-8"))
    tracked_cat = ROOT / "graph/entity_categories.json"
    categories = json.loads(
        (tracked_cat if tracked_cat.exists() else SEARCH / "entity_categories.json").read_text(
            encoding="utf-8"
        )
    )
    labels = categories["entities"]
    live_review = SEARCH / "identity_review.json"
    review_bytes = (live_review if live_review.exists() else REVIEW).read_bytes()
    review = EntityReview.load(graph, review_bytes)
    doc_rows = read_jsonl(SEARCH / "doc_texts.jsonl")
    upload_rows = read_jsonl(UPLOADS)
    _, fusion = load_visual(
        SEARCH, [r["asset_id"] for r in doc_rows], args.device, encoder=image_encoder
    )
    payloads = asset_payloads(doc_rows, review, categories)
    descriptions = load_descriptions(ROOT / "graph/taxonomy-v1.json", categories["taxonomy_sha256"])
    client = connect(os.environ["QDRANT_URL"], os.environ.get("QDRANT_API_KEY"), timeout=60)

    pipeline = SearchPipeline(
        graph,
        np.load(SEARCH / "entity_dense.npy"),
        text_encoder,
        client,
        COLLECTION,
        settings=Settings(),
        review=review,
        short_aliases=short["aliases"],
        suppressed_aliases=short["suppressed"]["aliases"],
        categories=categories,
        category_descriptions=descriptions,
        image_encoder=image_encoder,
        fusion=fusion,
        payloads=payloads,
    )

    names = {e["id"]: e["name"] for e in graph["entities"]}
    ids_by_name = {e["name"]: e["id"] for e in graph["entities"]}
    box_texts = build_entity_box_texts(doc_rows, upload_rows, review)
    doc_blobs: dict[str, list[str]] = defaultdict(list)
    for row in doc_rows:
        for eid in review.result_ids(row["asset_id"], row.get("entity_ids") or []):
            doc_blobs[eid].append(normalize(row.get("doc_text") or ""))
    doc_texts_by_entity = {
        eid: normalize(names.get(eid, "")) + "\n" + " ".join(parts)
        for eid, parts in doc_blobs.items()
    }

    med_scope = drug_scope(labels, "medicine") & pipeline.entities.keys()

    def run_pair(query_text: str) -> tuple[dict, dict]:
        asked = audiences(query_text)

        gen_resp = pipeline.search(query_text)
        gen_hits = gen_resp["results"]
        gen_products = distinct_products(gen_hits, review.canonical, limit=SHOWN)
        would_caution = [
            eid
            for eid in gen_products
            if product_cautions(eid, names.get(eid, ""), pipeline.enrichment, box_texts, asked)
        ]
        gen_info = {
            "products": gen_products,
            "empty": not gen_hits,
            "status": gen_resp["trace"]["status"],
            "relation": gen_resp["trace"].get("relation"),
            "fusion_used": gen_resp["trace"]["channels"]["img"] == "ready",
            "dedup": dedup_stats(gen_hits, review.canonical),
            "would_caution": would_caution,
        }

        drg_resp = pipeline.search(query_text, scope=med_scope)
        cards = drug_cards(pipeline, drg_resp, labels, med_scope, limit=SHOWN)
        cautioned = []
        for card in cards:
            flags = product_cautions(
                card["entity_id"], card["name"], pipeline.enrichment, box_texts, asked
            )
            card["cautions"] = flags
            if flags:
                cautioned.append(card["entity_id"])
        drg_info = {
            "products": [c["entity_id"] for c in cards],
            "direct": [c["entity_id"] for c in cards if c["reason"] != "content"],
            "cautioned": cautioned,
            "empty": not cards,
            "status": drg_resp["trace"]["status"],
            "relation": drg_resp["trace"].get("relation"),
            "fusion_used": drg_resp["trace"]["channels"]["img"] == "ready",
        }
        return gen_info, drg_info

    judgments = {r["qid"]: r for r in read_jsonl(ROOT / "eval/drug-v2/judgments.jsonl")}

    print(f"running eval/drug-v2 ({len(queries_v2)} queries)...", flush=True)
    v2_gen, v2_drg = {}, {}
    for q in queries_v2:
        v2_gen[q["qid"]], v2_drg[q["qid"]] = run_pair(q["query"])

    print(f"running domain stress probes ({len(STRESS_PROBES)} queries)...", flush=True)
    st_gen, st_drg = {}, {}
    for probe in STRESS_PROBES:
        st_gen[probe["id"]], st_drg[probe["id"]] = run_pair(probe["query"])

    print(f"running facet compliance probes ({len(FACET_PROBES)} queries)...", flush=True)
    facet_results = []
    for fp in FACET_PROBES:
        raw_scope = drug_scope(labels, "medicine", fp["groups"], fp["forms"])
        f_scope = raw_scope & pipeline.entities.keys()
        f_resp = pipeline.search(fp["query"], scope=f_scope)
        f_cards = drug_cards(pipeline, f_resp, labels, f_scope, limit=SHOWN)
        compliant = 0
        for card in f_cards:
            lbl = labels.get(card["entity_id"]) or {}
            form_id = form_group(lbl.get("form_factor")) or "unknown"
            g_ok = not fp["groups"] or drug_group(lbl.get("category")) in fp["groups"]
            f_ok = not fp["forms"] or form_id in fp["forms"]
            compliant += bool(g_ok and f_ok)
        facet_results.append(
            {
                "id": fp["id"],
                "query": fp["query"],
                "groups": fp["groups"],
                "forms": fp["forms"],
                "cards": len(f_cards),
                "compliant_share": compliant / len(f_cards) if f_cards else 1.0,
            }
        )

    if text_encoder.dirty or image_encoder.dirty:
        try:
            args.cache.parent.mkdir(parents=True, exist_ok=True)
            np.savez(args.cache, **store)
        except OSError:
            pass

    drug_v2_report = compare_drug_v2(queries_v2, v2_gen, v2_drg, judgments, ids_by_name, labels)
    ing_gt_report = evaluate_ingredient_ground_truth(
        queries_v2, v2_gen, v2_drg, pipeline.enrichment, doc_texts_by_entity, med_scope
    )
    stress_report = evaluate_stress_probes(STRESS_PROBES, st_gen, st_drg, labels, names)

    report = {
        "drug_v2": drug_v2_report,
        "ingredient_ground_truth": ing_gt_report,
        "stress_suite": stress_report,
        "facet_compliance": {
            "queries": len(facet_results),
            "mean_cards": round(float(np.mean([r["cards"] for r in facet_results])), 3),
            "mean_compliant_share": round(
                float(np.mean([r["compliant_share"] for r in facet_results])), 3
            ),
            "probes": facet_results,
        },
    }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {args.out}")
    print(
        json.dumps(
            {
                "drug_v2_configs": drug_v2_report["configs"],
                "drug_v2_recall_coverage": drug_v2_report["recall_coverage"],
                "drug_v2_diff_full": drug_v2_report["drug_medicine_minus_general_full"],
                "drug_v2_diff_equal_k": drug_v2_report["drug_medicine_minus_general_equal_k"],
                "drug_v2_structural": drug_v2_report["structural"],
                "ingredient_ground_truth": ing_gt_report["summary"],
                "stress_by_group": stress_report["by_group"],
                "facet_compliance": {
                    k: v for k, v in report["facet_compliance"].items() if k != "probes"
                },
            },
            ensure_ascii=False,
            indent=1,
        )
    )


if __name__ == "__main__":
    main()
