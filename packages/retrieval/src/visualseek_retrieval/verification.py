"""Second-model check of the labels an LLM gave a new entity: claims -> verdicts -> what may
enter the graph.

One model classifies and enriches (Codex), another judges every value it produced (Antigravity).
No I/O here; the CSV import job (visualseek_api/application/imports.py) calls the models.

Each value is a claim with an id (c1, c2 ...), so the verifier only answers per id. Its output
format is not trusted: 9router does not enforce a JSON schema for Antigravity models, which add
code fences, rename keys or leave claims out.

What a verdict does:
  * a relation or attribute enters the graph only when confirmed; a rejected one is removed and an
    unsure one is held back (an admin can still add it on the product page);
  * the classification stays, because a product needs one: a rejected category or product type
    takes the verifier's fix when that is usable, else it is flagged for a person.
The verifier cannot add relations.
"""

from __future__ import annotations

import json
from collections import Counter

from visualseek_retrieval.text import normalize

PROMPT_VERSION = "verify-v1"
VERDICTS = ("confirmed", "rejected", "unsure")
CLASS_FIELDS = ("category", "product_type")
TEXT_FIELDS = ("brand", "origin", "form_factor", "target_audience", "material")
LIST_FIELDS = ("treats", "ingredients", "fits")
MAX_PRODUCT_TYPE = 80
MAX_REASON = 200
NO_ANSWER = "Bên kiểm chứng không trả lời mục này"

SYSTEM = """You are the second, independent reviewer of product facts that another model extracted
for the graph of a Vietnamese product image search engine. A wrong fact becomes a wrong graph edge
that sends users to the wrong products, so judge each claim on its own.

For each entity you get numbered evidence snippets (n = names, b = brand candidates, t = page
titles, d = page descriptions, o = OCR text read from the images, noisy) and claims with ids
c1, c2 and so on.

One entity gathers several web listings of the same product or product line, so snippets may
describe different variants. A claim holds when it is true of any listing of this product: a
part sold for three car models in three listings fits all three. OCR text from one image never
outweighs a listing title.

Give every claim exactly one verdict:
- "confirmed": the snippets state or clearly imply it, or it is well-established general
  knowledge about exactly this named product.
- "rejected": the snippets contradict it, it describes another product or the seller instead of
  this product, or it is invented.
- "unsure": you cannot tell either way. Do not confirm a claim only because it sounds plausible.

What each field means (the other model was given the same definitions; judge by them):
- category: the taxonomy id below that fits the product. product_type: the generic kind of
  product in Vietnamese, 1-5 words, without brand or model.
- brand: the maker, never a shop or website (Shopee, Lazada, Tiki, Bach hoa XANH ...).
- treats: a medical condition, symptom, or functional purpose or use this product serves. Any
  real use counts, medical or not ("giảm đau", "tẩy rỉ sét", "xúc gạt", "ốp lát").
- ingredients: its active pharmaceutical ingredients or main raw components.
- fits: vehicle models, bike groupsets or device models this part or accessory is for.
- origin: a regional specialty place, craft village or country of origin that is stated or that
  defines the product. A company address, a shop or a delivery destination is not an origin.
- form_factor: dosage form or physical form ("viên nén", "kem bôi", "không dây"). The kind of
  product itself is not a form.
- target_audience: the target users, or the target vehicle or animal group ("trẻ em", "nữ",
  "chó", "ô tô", "xe máy" are all valid values).
- material: the primary physical material.

When you reject a category or product_type claim, put the right value in "fix" (for category,
an id from the taxonomy below). For every other claim leave "fix" empty.
- Never add claims of your own.

Write "reason" in Vietnamese, at most 15 words, for rejected and unsure claims; else leave it "".

Answer with JSON only, without a code fence, in exactly this shape: one result per entity, "key"
being the key of its "### " header (e1, e2 ...), and one verdict for every claim id.
{"results":[{"key":"e1","verdicts":[{"id":"c1","verdict":"confirmed","reason":"","fix":""}]}]}

Taxonomy:
"""


def reply_schema() -> dict:
    """JSON schema of the reply, for models whose provider enforces one."""
    verdict = {
        "type": "object",
        "properties": {
            "id": {"type": "string"},
            "verdict": {"type": "string", "enum": list(VERDICTS)},
            "reason": {"type": "string"},
            "fix": {"type": "string"},
        },
    }
    result = {
        "type": "object",
        "properties": {"key": {"type": "string"}, "verdicts": {"type": "array", "items": verdict}},
    }
    return {"type": "object", "properties": {"results": {"type": "array", "items": result}}}


def claims_of(label: dict, enrich: dict | None) -> list[dict]:
    """Every non-empty value of a label and its enrichment, as {id, field, value}."""
    values: list[tuple[str, str]] = []
    for field in CLASS_FIELDS:
        values.append((field, str(label.get(field) or "")))
    enrich = enrich or {}
    for field in TEXT_FIELDS:
        value = enrich.get(field)
        values.append((field, value if isinstance(value, str) else ""))
    for field in LIST_FIELDS:
        items = enrich.get(field)
        for item in items if isinstance(items, list) else []:
            values.append((field, item if isinstance(item, str) else ""))
    kept = [(f, v.strip()) for f, v in values if v.strip()]
    return [{"id": f"c{i}", "field": f, "value": v} for i, (f, v) in enumerate(kept, 1)]


def render_claims(claims: list[dict], category_names: dict) -> str:
    lines = []
    for claim in claims:
        value = claim["value"]
        if claim["field"] == "category" and value in category_names:
            value = f"{value} ({category_names[value][0]})"
        lines.append(f"[{claim['id']}] {claim['field']} = {value}")
    return "\n".join(lines)


def parse_reply(text: str) -> list[dict]:
    """The result rows of a reply: {"results": [...]} or {"e1": {...}}, with or without a code
    fence or prose around it. Raises ValueError when there is no such object."""
    decoder = json.JSONDecoder()
    position = 0
    while True:
        start = text.find("{", position)
        if start < 0:
            raise ValueError("no usable JSON object in the reply")
        try:
            obj, end = decoder.raw_decode(text[start:])
        except json.JSONDecodeError:
            position = start + 1
            continue
        position = start + end
        if isinstance(obj.get("results"), list):
            return [row for row in obj["results"] if isinstance(row, dict)]
        keyed = [dict(v, key=k) for k, v in obj.items() if isinstance(v, dict) and "verdicts" in v]
        if keyed:
            return keyed


def match_rows(rows: list[dict], names: dict[str, str]) -> dict[str, dict]:
    """``names``: batch key -> entity name. A row belongs to the key it states, or to the one
    entity whose name it states instead. Rows are never matched by position."""
    by_name: dict[str, list[str]] = {}
    for key, name in names.items():
        by_name.setdefault(normalize(name), []).append(key)
    out: dict[str, dict] = {}
    for row in rows:
        stated = str(row.get("key") or "")
        key = stated if stated in names else None
        if key is None:
            owners = by_name.get(normalize(stated)) or []
            key = owners[0] if len(owners) == 1 else None
        if key is not None and key not in out:
            out[key] = row
    return out


def verdicts_of(row: dict, claims: list[dict]) -> dict[str, dict] | None:
    """claim id -> {verdict, reason, fix}. None when the row answers less than half of the
    claims: that is a broken reply, and treating it as "unsure" would strip every relation."""
    wanted = {claim["id"] for claim in claims}
    out: dict[str, dict] = {}
    listed = row.get("verdicts")
    for item in listed if isinstance(listed, list) else []:
        if not isinstance(item, dict):
            continue
        claim_id = str(item.get("id") or "")
        verdict = str(item.get("verdict") or "").strip().lower()
        if claim_id in wanted and claim_id not in out and verdict in VERDICTS:
            out[claim_id] = {
                "verdict": verdict,
                "reason": " ".join(str(item.get("reason") or "").split())[:MAX_REASON],
                "fix": " ".join(str(item.get("fix") or "").split()),
            }
    return out if 2 * len(out) >= len(wanted) else None


def apply_verdicts(
    label: dict, enrich: dict | None, claims: list[dict], verdicts: dict, category_ids
) -> tuple[dict, dict | None, list[dict]]:
    """(label, enrichment, checks) after the review. ``checks`` has one row per claim with its
    verdict and outcome: kept, removed (rejected relation), held (unsure relation), corrected
    (classification replaced by the fix) or flagged (classification a person should look at)."""
    label = dict(label)
    enrich = None if enrich is None else dict(enrich)
    dropped: set[tuple[str, str]] = set()
    checks = []
    for claim in claims:
        field, value = claim["field"], claim["value"]
        answer = verdicts.get(claim["id"]) or {"verdict": "unsure", "reason": NO_ANSWER, "fix": ""}
        verdict, fix = answer["verdict"], answer["fix"]
        check = {"field": field, "value": value, "verdict": verdict, "reason": answer["reason"]}
        if verdict == "confirmed":
            check["outcome"] = "kept"
        elif field in CLASS_FIELDS:
            usable = bool(fix) and fix != value and verdict == "rejected"
            if field == "category":
                usable = usable and fix in category_ids
            else:
                usable = usable and len(fix) <= MAX_PRODUCT_TYPE
            if usable:
                label[field] = fix
                check.update(outcome="corrected", fix=fix)
            else:
                check["outcome"] = "flagged"
        else:
            dropped.add((field, value))
            check["outcome"] = "removed" if verdict == "rejected" else "held"
        checks.append(check)
    if enrich is not None:
        for field in TEXT_FIELDS:
            if (field, str(enrich.get(field) or "").strip()) in dropped:
                enrich[field] = ""
        for field in LIST_FIELDS:
            items = enrich.get(field)
            if isinstance(items, list):
                enrich[field] = [
                    item
                    for item in items
                    if isinstance(item, str) and (field, item.strip()) not in dropped
                ]
    return label, enrich, checks


def tally(checks: list[dict]) -> dict[str, int]:
    verdicts = Counter(c["verdict"] for c in checks)
    outcomes = Counter(c["outcome"] for c in checks)
    return {
        "claims": len(checks),
        **{v: verdicts[v] for v in VERDICTS},
        "corrected": outcomes["corrected"],
        "flagged": outcomes["flagged"],
    }
