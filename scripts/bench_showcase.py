"""showcase-v1: 100 queries on what the search does best, run through the general search and,
for the drug queries, through the drug section too.

``build`` writes the queries and their answer keys from the catalogue alone (names, brands,
category labels, graph edges), with a fixed seed. It never runs a search, so no query is kept
or dropped by how the system answers it. ``run`` scores the frozen file once.

Answer keys, by how independent they are of the pipeline (``key_source``):
  name      the product the query names: independent
  brand     MADE_BY edges (the graph the brand path also uses)
  labels    category / ingredient labels (also used by the pipeline, ~98 % right)
  graph     TREATS / ORIGIN edges: the flow is checked against its own graph
  human     eval/descriptive-v1 test grades
  reject    a search about nothing in the catalogue: it must be refused

Products are the unit, so the two flows compare: the general search shows images (several of
one product), the drug section shows product cards. Per query, on the first 10 products shown:
P (share of them in the key), R@10 = found / min(10, key), nDCG@10, Hit@1; plus image-level
Recall@10 for the general flow, leaks of excluded products, rejection, and for drug queries the
share of shown products that are medicines.

  python scripts/bench_showcase.py build
  python scripts/bench_showcase.py run --out <run.json>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import re
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
for extra in ("scripts", "packages/retrieval/src", "services/api/src"):
    sys.path.insert(0, str(ROOT / extra))

from tune_fusion import load_eval, ndcg_at_10, paired_bootstrap  # noqa: E402

from visualseek_retrieval.text import normalize  # noqa: E402

SET = ROOT / "eval/showcase-v1"
SEED = 2026113001
K = 10
MEDICINE_KINDS = ("drug.oral", "drug.injection", "drug.topical", "drug.traditional")

# Written by hand before any search was run. Not in silver, oos-v1 or the drug-v2 stress probes.
OFF_TOPIC = (
    "bài thơ Tây Tiến của Quang Dũng",
    "kết quả bóng chuyền SEA Games",
    "cách tính điểm trung bình môn học",
    "giá xăng hôm nay",
    "luật hôn nhân và gia đình",
    "dự báo đường đi của bão số 5",
    "ý nghĩa của tên Minh Anh",
)
# Pharmacy searches that do not say "thuốc", with the categories that answer them.
PHARMACY_WORDS = (
    ("kem bôi trị ngứa", ("drug.topical",)),
    ("gel bôi giảm đau xương khớp", ("drug.topical",)),
    ("cao dán giảm đau", ("drug.topical", "drug.traditional")),
    ("viên nhai trị đầy hơi", ("drug.oral",)),
    ("ống tiêm kháng sinh", ("drug.injection",)),
    ("siro an thần", ("drug.oral", "drug.traditional")),
)
# Complaints and ingredients already in drug-v2 or its stress probes (whole words, folded).
SEEN_DRUG_WORDS = (
    "da day", "trao nguoc", "ho", "dau dau", "tieu duong", "dai thao duong", "huyet ap",
    "di ung", "tao bon", "mat ngu", "mo mau", "khang sinh", "viem hong", "gan", "gut",
    "tieu chay", "sot", "giam dau", "nam", "paracetamol", "amoxicillin", "metformin",
    "fexofenadin", "losartan", "codein",
)  # fmt: skip
SEEN_DRUG_NAMES = ("nexium", "colflox", "telfast", "glycomet", "acigmentin", "agiclovir")
STARTS_WITH_VERB = ("giam", "ha", "tri", "chong", "khang", "dieu tri", "cam", "an than", "bo")


def jsonl(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def has_words(text: str, phrase: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", normalize(text)) is not None


# ---- build -----------------------------------------------------------------------------------
class Catalogue:
    def __init__(self, service) -> None:
        from tune_text_search import Catalogue as Images

        from visualseek_retrieval.drug_search import drug_scope

        self.service = service
        self.pipeline = service.pipeline
        self.labels = service.categories["entities"]
        self.images = Images(service)
        self.assets = self.images.assets
        known = {e for e, a in self.assets.items() if e in self.pipeline.entities and a}
        self.medicine = frozenset(drug_scope(self.labels, "medicine")) & known
        self.general = sorted(
            e
            for e in known
            if not (self.category(e) or "drug").startswith("drug") and len(self.assets[e]) >= 3
        )
        cores = defaultdict(int)
        for entity in self.pipeline.graph["entities"]:
            for text in {entity["name"], entity.get("core") or entity["name"]}:
                cores[normalize(text)] += 1
        self.unique = {
            e for e in known if cores[normalize(self.core(e))] == 1 and len(self.core(e)) >= 4
        }

    def category(self, entity_id: str) -> str | None:
        return (self.labels.get(entity_id) or {}).get("category")

    def core(self, entity_id: str) -> str:
        entity = self.pipeline.entities[entity_id]
        return (entity.get("core") or entity["name"]).strip()

    def brand_products(self, brand_id: str) -> set[str]:
        canonical = self.pipeline.review.canonical
        return {canonical(e) for e in self.pipeline.by_brand.get(brand_id, ())} & set(self.assets)

    def related(self, rel: str, node_id: str) -> set[str]:
        index = self.pipeline.enrichment
        canonical = self.pipeline.review.canonical
        return {canonical(e) for e in index.by_node.get((rel, node_id), ())}

    def written(self, entity_id: str) -> str:
        """Name, ingredient labels and picture descriptions of a product, folded."""
        index = self.pipeline.enrichment
        labels = [index.nodes[v]["label"] for v in index.values_of("HAS_INGREDIENT", [entity_id])]
        texts = (self.pipeline.product_texts or {}).get(entity_id, [])
        return normalize(" ; ".join([self.pipeline.entities[entity_id]["name"], *labels, *texts]))


def build(args: argparse.Namespace) -> None:
    from benchmark_modes import load_service

    from visualseek_retrieval.enrichment import is_vietnamese_place

    cat = Catalogue(load_service())
    pipeline, rng = cat.pipeline, random.Random(SEED)
    out: list[dict] = []

    def add(part, group, query, key, source, **extra):
        out.append(
            {
                "id": f"{group[0]}{sum(q['group'] == group for q in out) + 1:02d}",
                "part": part,
                "group": group,
                "query": query,
                "key": sorted(key),
                "key_source": source,
                **extra,
            }
        )

    def pick(pool, n, used=None):
        pool = sorted(set(pool) - (used or set()))
        rng.shuffle(pool)
        return pool[:n]

    used: set[str] = set()
    named = pick(cat.unique & set(cat.general), 10, used)
    for i, e in enumerate(named):
        used.add(e)
        query = cat.core(e) if i % 2 == 0 else normalize(cat.core(e))
        add("general", "A_named", query, {e}, "name")

    brands = [
        b
        for b in sorted(pipeline.brands)
        if len(cat.brand_products(b) & set(cat.general)) >= 4
        and len(pipeline.brands[b]["name"]) >= 3
    ]
    rng.shuffle(brands)
    for i, b in enumerate(brands[:7]):
        name = pipeline.brands[b]["name"]
        query = (f"sản phẩm {name}", f"đồ của hãng {name}", name)[i % 3]
        add("general", "B_brand", query, cat.brand_products(b), "brand")

    for _ in range(7):
        a, b = pick(cat.unique & set(cat.general), 2, used)
        while pipeline._entity_l1(a) == pipeline._entity_l1(b):
            (b,) = pick(cat.unique & set(cat.general), 1, used | {a})
        used |= {a, b}
        add("general", "C_two_items", f"{cat.core(a)} và {cat.core(b)}", {a, b}, "name",
            parts=[[a], [b]])  # fmt: skip

    hop_brands = [b for b in brands[7:] if len(cat.brand_products(b)) >= 4]
    for i, b in enumerate(hop_brands[:12]):
        products = cat.brand_products(b)
        anchors = sorted(products & cat.unique)
        if not anchors:
            continue
        x = rng.choice(anchors)
        rest = products - {x}
        if sum(q["group"] == "D_same_brand" for q in out) < 7:
            query = (
                f"sản phẩm khác của hãng làm {cat.core(x)}",
                f"hãng sản xuất {cat.core(x)} còn bán gì",
                f"các mẫu khác cùng hãng với {cat.core(x)}",
            )[i % 3]
            add("general", "D_same_brand", query, rest, "brand", leak=[x])
        elif sum(q["group"] == "E_exclusion" for q in out) < 5:
            name = pipeline.brands[b]["name"]
            query = (f"sản phẩm {name} trừ {cat.core(x)}", f"đồ {name} không lấy {cat.core(x)}")[
                i % 2
            ]
            add("general", "E_exclusion", query, rest, "brand", leak=[x])

    names = cat.service.categories["category_names"]
    kinds = defaultdict(set)
    for e in cat.general:
        kinds[cat.category(e)].add(e)
    fine = [
        c
        for c, members in sorted(kinds.items())
        if c and len(members) >= 8 and c in names and not c.startswith("other.")
    ]
    rng.shuffle(fine)
    for c in fine[:8]:
        # The whole category name, as a shopper would say it: "lốp và vành xe đạp".
        phrase = re.sub(r"\s*\(.*?\)", "", names[c]).replace("&", "và").lower()
        phrase = " ".join(phrase.replace(",", " ").split())
        add("general", "F_kind", phrase, kinds[c], "labels", category=c)

    index = pipeline.enrichment
    places = []
    for node_id, node in sorted(index.nodes.items()):
        if node["kind"] == "Place" and is_vietnamese_place(node["label"]):
            food = {e for e in cat.related("ORIGIN", node_id) if pipeline._entity_l1(e) == "food"}
            food &= set(cat.assets)
            if len(food) >= 2:
                places.append((node["label"], food))
    rng.shuffle(places)
    for label, food in places[:5]:
        add("general", "G_place", f"đặc sản {label}", food, "graph")

    described, _ = load_eval()
    attribute = [q for q in described if q["split"] == "test" and q["kind"] == "attribute"]
    for q in rng.sample(attribute, 6):
        add("general", "H_looks", q["query"], [], "human", descriptive_qid=q["qid"])

    for query in OFF_TOPIC:
        add("general", "I_off_topic", query, [], "reject")

    # ---- drugs ----
    drugs = [
        e
        for e in sorted(cat.medicine & cat.unique)
        if not any(n in normalize(cat.core(e)) for n in SEEN_DRUG_NAMES)
    ]
    for i, e in enumerate(pick(drugs, 8)):
        query = cat.core(e) if i % 2 == 0 else f"thuốc {normalize(cat.core(e))}"
        add("drug", "J_drug_name", query, {e}, "name")

    def fresh(label: str) -> bool:
        return not any(has_words(label, w) for w in SEEN_DRUG_WORDS)

    ingredients = []
    for node_id, node in sorted(index.nodes.items()):
        if node["kind"] == "Ingredient" and fresh(node["label"]):
            carriers = cat.related("HAS_INGREDIENT", node_id) & cat.medicine
            if 3 <= len(carriers) <= 40:
                ingredients.append((node["label"], carriers))
    rng.shuffle(ingredients)
    for i, (label, carriers) in enumerate(ingredients[:8]):
        query = (f"thuốc chứa {label}", f"thuốc có hoạt chất {label}")[i % 2]
        add("drug", "K_ingredient", query, carriers, "labels")

    complaints = []
    for node_id, node in sorted(index.nodes.items()):
        if node["kind"] == "Purpose" and fresh(node["label"]):
            treated = cat.related("TREATS", node_id) & cat.medicine
            if 3 <= len(treated) <= 40:
                complaints.append((node["label"], treated))
    rng.shuffle(complaints)

    def asking(label: str) -> str:
        verb = normalize(label).startswith(STARTS_WITH_VERB) or normalize(label).startswith("dau")
        return f"thuốc {label}" if verb else f"thuốc trị {label}"

    for label, treated in complaints[:8]:
        add("drug", "L_complaint", asking(label), treated, "graph")

    without = []
    for label, treated in complaints[8:]:
        listed = {e for e in treated if index.values_of("HAS_INGREDIENT", [e])}
        for value in sorted({v for e in listed for v in index.values_of("HAS_INGREDIENT", [e])}):
            name = index.nodes[value]["label"]
            if name in {w[1] for w in without}:
                continue  # one substance per question
            carriers = {e for e in cat.medicine if has_words(cat.written(e), normalize(name))}
            allowed = listed - carriers
            if len(name) >= 4 and listed & carriers and len(allowed) >= 2:
                without.append((label, name, allowed, carriers))
                break
    for label, name, allowed, carriers in without[:4]:
        add("drug", "M_without", f"{asking(label)} không chứa {name}", allowed, "labels",
            leak=sorted(carriers))  # fmt: skip

    taken = {label for label, *_ in without[:4]}
    for (label, treated), who in zip(
        [c for c in complaints[8:] if c[0] not in taken],
        ("cho trẻ em", "cho bà bầu", "khi mang thai", "cho phụ nữ cho con bú"),
        strict=False,
    ):
        add("drug", "N_audience", f"{asking(label)} {who}", treated, "graph")

    for query, kinds_wanted in PHARMACY_WORDS:
        key = {e for e in cat.medicine if cat.category(e) in kinds_wanted}
        add("drug", "O_no_thuoc", query, key, "labels", categories=list(kinds_wanted))

    SET.mkdir(parents=True, exist_ok=True)
    body = "".join(json.dumps(q, ensure_ascii=False) + "\n" for q in out)
    (SET / "queries.jsonl").write_text(body, encoding="utf-8", newline="\n")
    manifest = {
        "built": time.strftime("%Y-%m-%d %H:%M"),
        "seed": SEED,
        "queries": len(out),
        "by_group": {
            g: sum(q["group"] == g for q in out) for g in sorted({q["group"] for q in out})
        },
        "graph_fingerprint": pipeline.graph["fingerprint"],
        "sha256": hashlib.sha256(body.encode()).hexdigest(),
        "search_run_while_building": False,
    }
    (SET / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=1))


# ---- run -------------------------------------------------------------------------------------
def product_metrics(shown: list[str], key: set[str]) -> dict:
    top = shown[:K]
    ok = [e in key for e in top]
    ideal = min(K, len(key))
    idcg = sum(1 / math.log2(i + 2) for i in range(ideal))
    return {
        "p": sum(ok) / len(top) if top else 0.0,
        "r10": sum(ok) / ideal if ideal else 0.0,
        "ndcg10": sum(1 / math.log2(i + 2) for i, good in enumerate(ok) if good) / idcg
        if idcg
        else 0.0,
        "hit1": float(bool(ok) and ok[0]),
    }


def score(q: dict, shown: list[str], rejected: bool, cat=None, image_ids=None) -> dict:
    key = set(q["key"])
    out: dict = {"rejected": float(rejected), "products": len(shown[:K])}
    if q["group"] == "I_off_topic":
        return out
    if q["group"] == "H_looks":
        grades = next(x for x in load_eval()[0] if x["qid"] == q["descriptive_qid"])["grades"]
        out["ndcg10_human"] = ndcg_at_10(image_ids or [], grades)
        return out
    out.update(product_metrics(shown, key))
    if "leak" in q:
        out["leak"] = float(bool(set(q["leak"]) & set(shown[:K])))
    if "parts" in q:
        out["all_parts"] = float(all(set(p) & set(shown[:K]) for p in q["parts"]))
    if q["part"] == "drug" and cat is not None:
        top = shown[:K]
        out["medicine_share"] = sum(e in cat.medicine for e in top) / len(top) if top else 0.0
    if image_ids is not None and cat is not None:
        relevant = set().union(*(cat.assets.get(e, set()) for e in key)) if key else set()
        if relevant:
            out["image_r10"] = len(set(image_ids[:K]) & relevant) / min(K, len(relevant))
    return out


def run(args: argparse.Namespace) -> None:
    from benchmark_modes import load_service

    queries = jsonl(SET / "queries.jsonl")
    manifest = json.loads((SET / "manifest.json").read_text(encoding="utf-8"))
    body = (SET / "queries.jsonl").read_text(encoding="utf-8")
    if hashlib.sha256(body.encode()).hexdigest() != manifest["sha256"]:
        raise SystemExit("queries.jsonl changed after it was frozen")
    service = load_service()
    cat = Catalogue(service)

    def general(query: str):
        tick = time.perf_counter()
        body = service.executor.submit(service.search, query).result()
        ms = (time.perf_counter() - tick) * 1000
        ids = [h["asset_id"] for h in body["results"]]
        shown = list(dict.fromkeys(e for h in body["results"] for e in h["entity_ids"]))
        return ms, shown, body["out_of_scope"] or not ids, ids, {}

    def drug(query: str):
        tick = time.perf_counter()
        body = service.executor.submit(service.search_drugs, query, "medicine").result()
        ms = (time.perf_counter() - tick) * 1000
        cards = body["cards"]
        shown = [c["entity_id"] for c in cards]
        extra = {
            "cautioned": sum(bool(c.get("cautions")) for c in cards),
            "direct": sum(c["reason"] != "content" for c in cards),
        }
        return ms, shown, body["out_of_scope"] or not cards, None, extra

    for warm in ("chuột không dây", "thuốc ho", "Shimano"):
        general(warm)
        drug(warm)
    rows = []
    for q in queries:
        for flow, call in (("general", general), ("drug", drug)):
            if flow == "drug" and q["part"] != "drug":
                continue
            ms, shown, rejected, ids, extra = call(q["query"])
            rows.append(
                {
                    "id": q["id"],
                    "group": q["group"],
                    "part": q["part"],
                    "flow": flow,
                    "query": q["query"],
                    "ms": round(ms, 1),
                    "shown": shown[:K],
                    **extra,
                    "score": score(q, shown, rejected, cat, ids if flow == "general" else None),
                }
            )
    report = summarise(rows)
    report = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M"),
        "set": manifest,
        "settings": dict(service.pipeline.settings.__dict__),
        **report,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    args.out.with_suffix(".rows.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
    )
    print(json.dumps({k: report[k] for k in ("groups", "parts", "drug_flow_vs_general")},
                     ensure_ascii=False, indent=1))  # fmt: skip


def mean_scores(rows: list[dict]) -> dict:
    keys = sorted({k for r in rows for k in r["score"]})
    out = {"n": len(rows)}
    for key in keys:
        values = [r["score"][key] for r in rows if key in r["score"]]
        out[key] = round(float(np.mean(values)), 3)
    ms = [r["ms"] for r in rows]
    out["p50_ms"] = round(float(np.percentile(ms, 50)), 1)
    out["p95_ms"] = round(float(np.percentile(ms, 95)), 1)
    for extra in ("cautioned", "direct"):
        values = [r[extra] for r in rows if extra in r]
        if values:
            out[extra] = round(float(np.mean(values)), 2)
    return out


def summarise(rows: list[dict]) -> dict:
    groups = {}
    for group in sorted({r["group"] for r in rows}):
        for flow in ("general", "drug"):
            mine = [r for r in rows if r["group"] == group and r["flow"] == flow]
            if mine:
                groups[f"{group}/{flow}"] = mean_scores(mine)
    parts = {
        f"{part}/{flow}": mean_scores(mine)
        for part in ("general", "drug")
        for flow in ("general", "drug")
        if (mine := [r for r in rows if r["part"] == part and r["flow"] == flow])
    }
    by = {(r["id"], r["flow"]): r for r in rows}
    drug_ids = sorted({r["id"] for r in rows if r["part"] == "drug"})
    paired = {}
    for key in ("r10", "ndcg10", "p", "hit1", "medicine_share", "rejected"):
        diffs = [
            by[i, "drug"]["score"][key] - by[i, "general"]["score"][key]
            for i in drug_ids
            if key in by[i, "drug"]["score"] and key in by[i, "general"]["score"]
        ]
        if diffs:
            paired[key] = {
                "n": len(diffs),
                "delta": round(float(np.mean(diffs)), 3),
                "ci95": paired_bootstrap(diffs),
                "wins": sum(d > 1e-9 for d in diffs),
                "losses": sum(d < -1e-9 for d in diffs),
            }
    return {"groups": groups, "parts": parts, "drug_flow_vs_general": paired}


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("build").set_defaults(func=build)
    p = sub.add_parser("run")
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(func=run)
    args = parser.parse_args()
    if getattr(args, "out", None):
        args.out = args.out.resolve()  # load_service changes the working directory
    args.func(args)


if __name__ == "__main__":
    main()
