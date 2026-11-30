"""Search inside the drug catalogue, answered as one card per product.

Medicines and food supplements are two sections that never mix: a supplement is not a
medicine and does not replace one. A search runs the ordinary pipeline limited to the products
of one section (and of the chosen groups and dosage forms), then folds the images into
products and says why each one is there.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable

import numpy as np

from visualseek_retrieval.drugs import (
    FORM_LABELS,
    GROUP_LABELS,
    drug_group,
    form_group,
)
from visualseek_retrieval.image_search import ImageRanking, rank_images

SECTIONS = {
    "medicine": ("western", "traditional", "vaccine"),
    "supplement": ("supplement",),
}
UNKNOWN_FORM = "unknown"
IMAGES_PER_CARD = 3
# A complaint is offered as a shortcut when at least this many medicines carry it.
MIN_COMPLAINT_PRODUCTS = 5
MAX_COMPLAINTS = 12
IMAGE_CARDS = 5
# The other section is mentioned when its closest picture beats this section's by this much.
OTHER_SECTION_MARGIN = 0.01


def _form(label: dict) -> str:
    return form_group(label.get("form_factor")) or UNKNOWN_FORM


def drug_scope(
    labels: dict[str, dict],
    section: str,
    groups: list[str] | None = None,
    forms: list[str] | None = None,
) -> frozenset[str]:
    """The products of a section (``labels``: entity_categories "entities"), narrowed to the
    chosen drug groups and dosage forms. Veterinary products are in no section."""
    wanted = set(SECTIONS[section])
    if groups:
        wanted &= set(groups)
    return frozenset(
        entity_id
        for entity_id, label in labels.items()
        if drug_group(label.get("category")) in wanted and (not forms or _form(label) in forms)
    )


def _values(pipeline, rel: str, entity_id: str, matched: set[str]) -> list[dict]:
    """The relation values of a product, the ones the query matched first."""
    out = []
    for value_id in pipeline.enrichment.values_of(rel, [entity_id]):
        edge = pipeline.enrichment.edges.get((rel, entity_id, value_id)) or {}
        out.append(
            {
                "id": value_id,
                "label": pipeline.enrichment.nodes[value_id]["label"],
                "source": edge.get("source"),
                "reviewed": bool(edge.get("reviewed")),
                "matched": value_id in matched,
            }
        )
    return sorted(out, key=lambda v: not v["matched"])


def drug_cards(
    pipeline, result: dict, labels: dict[str, dict], scope: frozenset[str], limit: int = 10
) -> list[dict]:
    """``result`` of ``pipeline.search(..., scope=scope)`` as product cards, in rank order."""
    named = {pipeline.review.canonical(e) for e in result["plan"]["seeds"]}
    targets = named | {
        pipeline.review.canonical(t["id"])
        for t in (result["trace"].get("targets") or ())
        if "id" in t
    }
    images: dict[str, list[dict]] = {}
    for hit in result["results"]:
        in_scope = [eid for eid in hit["entity_ids"] if eid in scope]
        if not in_scope:
            continue
        matched_targets = [eid for eid in in_scope if eid in targets]
        for entity_id in matched_targets or in_scope:
            images.setdefault(entity_id, []).append(hit)
    relation = result["trace"]["relation"]
    asked = {value["id"] for value in result["trace"]["values"]}

    cards = []
    for entity_id, hits in list(images.items())[:limit]:
        label = labels.get(entity_id) or {}
        matched = (
            asked & set(pipeline.enrichment.values_of(relation, [entity_id])) if relation else set()
        )
        if entity_id in named:
            reason = "name"
        elif matched:
            reason = {"TREATS": "purpose", "HAS_INGREDIENT": "ingredient"}.get(relation, "relation")
        elif result["trace"].get("without") and entity_id in targets:
            reason = "without"
        else:
            reason = "content"
        asset_ids = [hit["asset_id"] for hit in hits]
        cards.append(
            _card(pipeline, entity_id, label, reason, matched, asset_ids, hits[0]["score"])
        )
    return cards


def _card(
    pipeline,
    entity_id: str,
    label: dict,
    reason: str,
    matched: set[str],
    asset_ids: list[str],
    score: float,
) -> dict:
    group = drug_group(label.get("category"))
    form = _form(label)
    return {
        "entity_id": entity_id,
        "name": pipeline.entities[entity_id]["name"],
        "group": group,
        "group_label": GROUP_LABELS.get(group, ""),
        # True: a person checked the product's category, which decides its section.
        "group_reviewed": label.get("source") == "human",
        "form": label.get("form_factor"),
        "form_group": form,
        "form_label": FORM_LABELS.get(form, "Chưa rõ dạng"),
        "reason": reason,
        "ingredients": _values(pipeline, "HAS_INGREDIENT", entity_id, matched),
        "purposes": _values(pipeline, "TREATS", entity_id, matched),
        "asset_ids": asset_ids[:IMAGES_PER_CARD],
        "score": score,
    }


def rank_drug_images(
    img: np.ndarray,
    asset_ids: list[str],
    query: np.ndarray,
    entities_of: Callable[[str], Iterable[str]],
    scope: frozenset[str],
) -> tuple[ImageRanking, dict[str, str | tuple[str, ...]]]:
    """Image-to-image ranking over the pictures of ``scope`` only, with the products of each.

    The rows are narrowed before ranking: medicines are a small part of the collection, and a
    cut over the whole of it could leave none. ``entities_of`` returns the products an image
    shows, none for an image that must not be shown."""
    product: dict[str, str | tuple[str, ...]] = {}
    rows: list[int] = []
    for row, asset_id in enumerate(asset_ids):
        found = sorted(scope.intersection(entities_of(asset_id)))
        if found:
            rows.append(row)
            product[asset_id] = found[0] if len(found) == 1 else tuple(found)
    kept = [asset_ids[row] for row in rows]
    return rank_images(img[np.array(rows, dtype=int)], kept, query, product.get), product


def _matches_product(entry: str | Iterable[str], entity_id: str) -> bool:
    return entry == entity_id if isinstance(entry, str) else entity_id in entry


def drug_image_cards(
    pipeline,
    ranking: ImageRanking,
    product: dict[str, str | tuple[str, ...]],
    labels: dict[str, dict],
    limit: int = IMAGE_CARDS,
) -> list[dict]:
    """The closest products of an image ranking as cards; ``score`` is the best cosine."""
    cards = []
    for match in ranking.products[:limit]:
        others = [a for a, _ in ranking.hits if _matches_product(product[a], match.entity_id)]
        label = labels.get(match.entity_id) or {}
        asset_ids = list(dict.fromkeys([match.asset_id, *others]))
        cards.append(
            _card(
                pipeline,
                match.entity_id,
                label,
                "image",
                set(),
                asset_ids,
                match.best_cosine,
            )
        )
    return cards


def drug_facets(pipeline, labels: dict[str, dict]) -> dict:
    """Per section: how many products each group and dosage form has, and, for medicines,
    the complaints common enough to offer as shortcuts."""
    out = {}
    for section in SECTIONS:
        scope = drug_scope(labels, section) & pipeline.entities.keys()
        groups = Counter(drug_group(labels[e]["category"]) for e in scope)
        forms = Counter(_form(labels[e]) for e in scope)
        out[section] = {
            "products": len(scope),
            "groups": [
                {"id": g, "label": GROUP_LABELS[g], "products": groups[g]}
                for g in SECTIONS[section]
                if groups[g]
            ],
            "forms": [
                {"id": f, "label": FORM_LABELS.get(f, "Chưa rõ dạng"), "products": n}
                for f, n in forms.most_common()
            ],
        }
    medicines = drug_scope(labels, "medicine")
    counts: Counter = Counter()
    names: dict[str, str] = {}
    for entity_id in medicines:
        for value_id in pipeline.enrichment.values_of("TREATS", [entity_id]):
            counts[value_id] += 1
            names[value_id] = pipeline.enrichment.nodes[value_id]["label"]
    out["complaints"] = [
        {"id": value_id, "label": names[value_id], "products": n}
        for value_id, n in sorted(counts.items(), key=lambda item: (-item[1], names[item[0]]))
        if n >= MIN_COMPLAINT_PRODUCTS
    ][:MAX_COMPLAINTS]
    return out
