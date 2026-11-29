import numpy as np

from visualseek_retrieval import lexical
from visualseek_retrieval.drug_search import (
    drug_cards,
    drug_facets,
    drug_image_cards,
    drug_scope,
    rank_drug_images,
)
from visualseek_retrieval.pipeline import SearchPipeline, Settings
from visualseek_retrieval.qdrant_store import (
    EntityBoosts,
    _channel_name,
    build_request,
    restrict_request,
)

NAMES = {
    "med1": "Famotidin",
    "med2": "Nexium",
    "med3": "Omicap",
    "sup": "Folimax",
    "vet": "Thuốc thú y",
    "soap": "Xà phòng",
}
CATEGORY = {
    "med1": "drug.oral",
    "med2": "drug.oral",
    "med3": "drug.injection",
    "sup": "drug.supplement",
    "vet": "drug.veterinary",
    "soap": "beauty.skincare",
}
GRAPH = {
    "edges": [],
    "brands": [],
    "entities": [
        {
            "id": i,
            "name": n,
            "core": n,
            "aliases": [n.lower()],
            "brand_id": None,
            "notes": [],
            "asset_count": 1,
        }
        for i, n in NAMES.items()
    ],
}
LABELS = {
    i: {
        "category": c,
        "category_l1": c.split(".")[0],
        "name": NAMES[i],
        "product_type": "Thuốc",
        "form_factor": "thuốc tiêm" if i == "med3" else "viên nén",
        "source": "human" if i == "med1" else "gemini",
    }
    for i, c in CATEGORY.items()
}
CATEGORIES = {
    "category_names": {},
    "entities": LABELS,
    "purposes": {"purpose:da-day": "dạ dày"},
    "edges": [
        {"src": i, "rel": "TREATS", "dst": "purpose:da-day", "source": "gemini"} for i in NAMES
    ],
}


def pipeline(**settings) -> SearchPipeline:
    return SearchPipeline(
        GRAPH,
        np.eye(len(NAMES), 8, dtype=np.float32),
        encoder=None,
        client=None,
        categories=CATEGORIES,
        settings=Settings(**settings),
    )


def plan(p: SearchPipeline, query: str, scope=None):
    return p.plan(query, p.spotter.spot(query, None), scope)


def test_sections_never_share_a_product() -> None:
    medicine = drug_scope(LABELS, "medicine")
    supplement = drug_scope(LABELS, "supplement")

    assert medicine == {"med1", "med2", "med3"}
    assert supplement == {"sup"}


def test_groups_and_forms_narrow_a_section() -> None:
    assert drug_scope(LABELS, "medicine", forms=["injection"]) == {"med3"}
    assert drug_scope(LABELS, "medicine", groups=["traditional"]) == set()
    # A group of the other section never leaks in.
    assert drug_scope(LABELS, "medicine", groups=["supplement"]) == set()


def test_a_complaint_targets_medicines_and_never_supplements() -> None:
    assert sorted(plan(pipeline(), "thuốc dạ dày").hops) == ["med1", "med2", "med3"]
    earlier = plan(pipeline(condition_supplements=True), "thuốc dạ dày")
    assert sorted(earlier.hops) == ["med1", "med2", "med3", "sup"]


def test_the_supplement_section_has_its_own_targets() -> None:
    p = pipeline(condition_min_targets=1)

    assert plan(p, "thuốc dạ dày", frozenset({"sup"})).hops == ["sup"]


def test_a_product_of_another_section_is_reported_not_searched() -> None:
    p = pipeline()
    medicine = drug_scope(LABELS, "medicine")
    spotted = plan(p, "Folimax", medicine)
    assert spotted.seeds == ["sup"]

    outside = p._restrict(spotted, medicine)

    assert spotted.seeds == [] and outside == ["Folimax"]
    assert spotted.no_target  # no unrelated medicines stand in for it


def test_a_relation_with_nothing_left_in_the_section_answers_nothing() -> None:
    p = pipeline()
    spotted = plan(p, "thuốc dạ dày")

    p._restrict(spotted, frozenset({"soap"}))

    assert spotted.hops == [] and spotted.no_target


def test_cards_are_products_with_their_reason_and_review_state() -> None:
    p = pipeline()
    scope = drug_scope(LABELS, "medicine")
    hits = [
        {"asset_id": a, "entity_ids": [e], "score": s}
        for a, e, s in [
            ("a1", "med2", 0.9),
            ("a2", "med2", 0.8),
            ("a3", "soap", 0.7),
            ("a4", "med1", 0.6),
        ]
    ]
    result = {
        "results": hits,
        "trace": {"relation": "TREATS", "values": [{"id": "purpose:da-day"}]},
        "plan": {"seeds": []},
    }

    cards = drug_cards(p, result, LABELS, scope)

    assert [c["entity_id"] for c in cards] == ["med2", "med1"]
    first, second = cards
    assert first["asset_ids"] == ["a1", "a2"] and first["reason"] == "purpose"
    assert first["purposes"] == [
        {
            "id": "purpose:da-day",
            "label": "dạ dày",
            "source": "gemini",
            "reviewed": False,
            "matched": True,
        }
    ]
    # A checked category is not a checked purpose.
    assert second["group_reviewed"] and not second["purposes"][0]["reviewed"]


def test_facets_count_each_section_apart() -> None:
    facets = drug_facets(pipeline(), LABELS)

    assert facets["medicine"]["products"] == 3 and facets["supplement"]["products"] == 1
    assert facets["complaints"] == []  # fewer than five medicines share the purpose


def test_the_scope_filters_every_channel_without_becoming_one() -> None:
    boosts = EntityBoosts(hops=["med1"])
    request = build_request([0.0] * 4, lexical.query_vector("dạ dày"), boosts, blocked_assets=[])

    limited = restrict_request(request, ["med1", "med2"])

    def filters(prefetch):
        yield prefetch.filter
        inner = prefetch.prefetch or []
        for item in inner if isinstance(inner, list) else [inner]:
            yield from filters(item)

    every = [f for top in limited["prefetch"] for f in filters(top)]
    assert len(every) == 4 and all(f is not None and "med2" in str(f) for f in every)
    assert "med2" in str(limited["query_filter"])
    channels = limited["prefetch"][0].prefetch
    assert [_channel_name(c) for c in channels] == ["dense", "sparse", "graph_prefetch"]
    assert "med2" not in str(request["prefetch"])  # the original request is left as it was


def test_a_photo_is_ranked_among_the_pictures_of_the_section_only() -> None:
    # 400 pictures of other goods sit closer to the photo than any medicine does, more than
    # the ranking reads: a cut over the whole collection would leave no medicine.
    others = [f"soap{i}" for i in range(400)]
    ids = [*others, "box1", "box2", "folimax", "hidden"]
    img = np.array([[1.0, 0.0]] * 400 + [[0.8, 0.6], [0.6, 0.8], [0.95, 0.312], [1.0, 0.0]])
    shows = {
        **{a: ["soap"] for a in others},
        "box1": ["med1"],
        "box2": ["med1"],
        "folimax": ["sup"],
        "hidden": [],  # blocked or hidden in admin
    }
    scope = drug_scope(LABELS, "medicine")

    ranking, product = rank_drug_images(img, ids, np.array([1.0, 0.0]), shows.get, scope)
    cards = drug_image_cards(pipeline(), ranking, product, LABELS)

    assert [c["entity_id"] for c in cards] == ["med1"]
    assert cards[0]["asset_ids"] == ["box1", "box2"] and cards[0]["reason"] == "image"
    assert cards[0]["score"] == ranking.best_cosine == 0.8


def test_a_section_without_pictures_answers_nothing() -> None:
    ranking, product = rank_drug_images(
        np.array([[1.0, 0.0]]),
        ["soap1"],
        np.array([1.0, 0.0]),
        lambda _: ["soap"],
        drug_scope(LABELS, "medicine"),
    )

    assert product == {} and ranking.hits == [] and ranking.weak
    assert drug_image_cards(pipeline(), ranking, product, LABELS) == []


def test_drug_cards_do_not_promote_bystander_on_target_hit() -> None:
    p = pipeline()
    scope = drug_scope(LABELS, "medicine")
    result = {
        "results": [
            {"asset_id": "a1", "entity_ids": ["med1", "med3"], "score": 1.8},
            {"asset_id": "a2", "entity_ids": ["med2"], "score": 0.7},
        ],
        "trace": {
            "relation": "TREATS",
            "values": [{"id": "purpose:da-day"}],
            "targets": [{"id": "med1", "label": "Famotidin"}],
        },
        "plan": {"seeds": []},
    }

    cards = drug_cards(p, result, LABELS, scope)

    assert [c["entity_id"] for c in cards] == ["med1", "med2"]


def test_rank_drug_images_credits_every_in_scope_entity_on_shared_photo() -> None:
    ids = ["shared_box"]
    img = np.array([[1.0, 0.0]], dtype=np.float32)
    shows = {"shared_box": ["med1", "med3"]}
    scope = drug_scope(LABELS, "medicine")

    ranking, product = rank_drug_images(img, ids, np.array([1.0, 0.0]), shows.get, scope)
    cards = drug_image_cards(pipeline(), ranking, product, LABELS)

    assert [c["entity_id"] for c in cards] == ["med1", "med3"]
    assert all(c["asset_ids"] == ["shared_box"] for c in cards)


def test_branch_scores_filter_deduplicates_scope_conditions() -> None:
    from visualseek_retrieval.qdrant_store import _flat_combined_filter

    boosts = EntityBoosts(hops=["med1"])
    request = build_request(
        [0.0] * 4, lexical.query_vector("dạ dày"), boosts, blocked_assets=["bad"]
    )
    limited = restrict_request(request, ["med1", "med2"])
    dense_channel = limited["prefetch"][0].prefetch[0]

    combined = _flat_combined_filter(dense_channel.filter, limited["query_filter"])

    assert combined is not None
    assert len(combined.must) == 1
    assert len(combined.must_not) == 1
