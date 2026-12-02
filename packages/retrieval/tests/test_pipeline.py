import numpy as np
from qdrant_client import QdrantClient, models

from visualseek_retrieval import lexical
from visualseek_retrieval.entity_review import EntityReview
from visualseek_retrieval.pipeline import SearchPipeline
from visualseek_retrieval.qdrant_store import EntityBoosts, build_request, point_id
from visualseek_retrieval.spotting import EntitySpotter

GRAPH = {
    "fingerprint": "test",
    "entities": [
        {
            "id": "kraken",
            "name": "Tai nghe Razer Kraken",
            "core": "Tai nghe Razer Kraken",
            "brand_id": "brand:razer",
            "aliases": ["kraken", "tai nghe razer kraken"],
        },
        {
            "id": "viper",
            "name": "Chuột Razer Viper",
            "core": "Chuột Razer Viper",
            "brand_id": "brand:razer",
            "aliases": ["chuot razer viper", "viper"],
        },
        {
            "id": "mx3",
            "name": "Chuột Logitech MX Master 3",
            "core": "Chuột Logitech MX Master 3",
            "brand_id": "brand:logitech",
            "aliases": ["chuot logitech mx master 3", "mx master 3"],
        },
        {
            "id": "chay",
            "name": "Bánh chay",
            "core": "Bánh chay",
            "brand_id": None,
            "aliases": ["banh chay"],
        },
        {"id": "ao1", "name": "Áo dài", "core": "Áo dài", "brand_id": None, "aliases": ["ao dai"]},
        {
            "id": "ao2",
            "name": "Áo dài (lụa)",
            "core": "Áo dài",
            "brand_id": None,
            "aliases": ["ao dai", "ao dai lua"],
        },
    ],
    "brands": [
        {"id": "brand:razer", "name": "Razer", "aliases": ["razer"]},
        {"id": "brand:logitech", "name": "Logitech", "aliases": ["logitech"]},
    ],
    "edges": [
        {"src": "kraken", "rel": "MADE_BY", "dst": "brand:razer"},
        {"src": "viper", "rel": "MADE_BY", "dst": "brand:razer"},
        {"src": "mx3", "rel": "MADE_BY", "dst": "brand:logitech"},
    ],
}
DENSE = np.eye(6, dtype=np.float32)


def pipeline() -> SearchPipeline:
    return SearchPipeline(GRAPH, DENSE, encoder=None, client=None)


def test_lexical_keeps_folded_and_accented_forms():
    assert lexical.tokens("Bánh chày") == ["banh", "~bánh", "chay", "~chày"]
    vector = lexical.query_vector("banh banh")
    assert len(vector.indices) == 1 and vector.values == [1.0]
    doc = lexical.document_vector("banh banh chay", avg_length=3)
    assert len(doc.indices) == 2 and max(doc.values) > min(doc.values)


def test_spotting_longest_match_and_accents():
    spotter = EntitySpotter(GRAPH, DENSE)
    found = spotter.spot("chuot logitech mx master 3 va kraken", None)
    assert found.entities == ["mx3", "kraken"]
    # Both sides accented and the tone differs: no link.
    assert spotter.spot("bánh chày", None).entities == []
    assert spotter.spot("banh chay", None).entities == ["chay"]
    assert spotter.spot("đồ Razer", None).brands == ["brand:razer"]


def test_ambiguous_alias_asks_back():
    plan = pipeline().plan("áo dài", EntitySpotter(GRAPH, DENSE).spot("áo dài", None))
    assert plan.clarification and {o["entity_id"] for o in plan.clarification[0]["options"]} == {
        "ao1",
        "ao2",
    }


def test_multi_hop_excludes_the_anchor():
    p = pipeline()
    query = "sản phẩm khác của hãng làm tai nghe Kraken"
    plan = p.plan(query, p.spotter.spot(query, None))
    assert plan.relation and plan.negation
    assert plan.anchors == ["kraken"] and plan.hops == ["viper"] and plan.seeds == []


def test_carve_is_not_negation():
    p = pipeline()
    query = "Chuột Razer Viper chạm khắc"
    plan = p.plan(query, p.spotter.spot(query, None))
    assert not plan.negation and plan.seeds == ["viper"]


def test_multi_intent_counts_intents():
    p = pipeline()
    query = "Chuột Logitech MX Master 3 và Kraken"
    plan = p.plan(query, p.spotter.spot(query, None))
    assert plan.seeds == ["mx3", "kraken"] and plan.intents == 2 and plan.hops == []


def test_request_is_one_query_with_formula_boosts():
    request = build_request(
        [0.1] * 4,
        lexical.query_vector("kraken"),
        EntityBoosts(seeds=["a"], hops=["b"], anchors=["c"]),
        depth=50,
    )
    assert isinstance(request["query"], models.FormulaQuery)
    terms = request["query"].formula.sum
    assert terms[0] == "$score" and len(terms) == 4
    fused = request["prefetch"][0]
    assert isinstance(fused.query, models.FusionQuery) and len(fused.prefetch) == 3
    plain = build_request([0.1] * 4, lexical.query_vector("x"), EntityBoosts())
    assert isinstance(plain["query"], models.FusionQuery) and len(plain["prefetch"]) == 2


def test_multi_hop_trace_reports_evidence_and_ranking_scores():
    graph = {
        **GRAPH,
        "edges": [
            {**edge, "source": "name", "confidence": 0.7, "reviewed": False}
            for edge in GRAPH["edges"]
        ],
    }
    client = QdrantClient(location=":memory:", force_disable_check_same_thread=True)
    client.create_collection(
        "test",
        vectors_config={"doc": models.VectorParams(size=6, distance=models.Distance.COSINE)},
        sparse_vectors_config={"sparse": models.SparseVectorParams()},
    )
    query = "sản phẩm khác của hãng làm tai nghe Kraken"
    sparse = lexical.query_vector(query)
    client.upsert(
        "test",
        points=[
            models.PointStruct(
                id=index,
                vector={
                    "doc": vector.tolist(),
                    "sparse": models.SparseVector(indices=sparse.indices, values=sparse.values),
                },
                payload={"asset_id": eid, "entity_ids": [eid], "brand_ids": ["brand:razer"]},
            )
            for index, (eid, vector) in enumerate(zip(("kraken", "viper"), DENSE[:2], strict=True))
        ],
    )

    class Encoder:
        def encode(self, _):
            return DENSE[:1]

    pipe = SearchPipeline(graph, DENSE, Encoder(), client, "test")
    response = pipe.search(query, with_branch_scores=True)
    trace = response["trace"]
    assert trace["relation"] == "MADE_BY" and trace["status"] == "expanded"
    assert trace["origins"][0]["id"] == "kraken"
    assert trace["targets"][0]["id"] == "viper"
    assert trace["excluded"][0]["id"] == "kraken"
    assert trace["values"][0]["label"] == "Razer"
    assert trace["values"][0]["origin_edges"][0]["evidence"] == [
        {"field": "name", "text": "Tai nghe Razer Kraken"}
    ]
    assert trace["values"][0]["target_edges"][0]["entity_id"] == "viper"
    hit = response["results"][0]
    assert hit["asset_id"] == "viper"
    assert hit["scores"]["dense"]["rank"] == 2
    assert hit["scores"]["sparse"]["score"] > 0
    assert hit["scores"]["graph_prefetch"]["rank"] == 1
    assert hit["scores"]["graph"] == 1.0
    assert hit["scores"]["img"] is None and trace["channels"]["img"] == "inactive"
    assert hit["score"] == hit["scores"]["rrf"] + hit["scores"]["graph"]

    # By default the branches are not replayed: same results, one request fewer.
    def replayed(*_, **__):
        raise AssertionError("query_batch_points is only for the trace")

    client.query_batch_points = replayed
    plain = pipe.search(query)
    assert [h["asset_id"] for h in plain["results"]] == [h["asset_id"] for h in response["results"]]
    assert plain["results"][0]["score"] == hit["score"]
    assert plain["results"][0]["scores"]["dense"] is None
    for name in ("dense", "sparse", "graph_prefetch"):
        assert plain["trace"]["channels"][name] == "not_requested"
    assert plain["trace"]["channels"]["graph"] == "ready"
    assert "qdrant_with_trace" not in plain["timings"]


def test_review_collapses_already_indexed_aliases_and_blocks_rejected_images():
    review = EntityReview(
        canonical_ids={"ao2": "ao1"},
        members={"ao1": ["ao2"]},
        rejected_labels={"bad": {"ao2"}, "shared": {"ao2"}},
        blocked_assets=["bad"],
    )
    spotter = EntitySpotter(GRAPH, DENSE, review)
    query = "áo dài"
    assert spotter.spot(query, None).entities == ["ao1"]
    assert not spotter.spot(query, None).ambiguous
    assert sum(eid == "ao1" for eid, _ in spotter.spot(query, DENSE[5], 6).dense_top) == 1
    assert review.indexed_ids(["ao1"]) == ["ao1", "ao2"]
    assert review.result_ids("valid", ["ao2"]) == ["ao1"]
    assert review.result_ids("shared", ["ao2", "viper"]) == ["viper"]
    request = build_request(
        DENSE[5].tolist(),
        lexical.query_vector(query),
        EntityBoosts(),
        blocked_assets=review.blocked_assets,
    )
    assert request["query_filter"].must_not[0].has_id == [point_id("bad")]


def test_trace_reports_unsupported_relation_and_ignored_negation():
    p = pipeline()
    query = "Ngoài Chuột Razer Viper, còn thuốc nào điều trị cùng bệnh không"
    plan = p.plan(query, p.spotter.spot(query, None))
    trace = p._trace(plan, None)
    assert [c["relation"] for c in trace["unsupported_cues"]] == ["TREATS"]
    assert trace["unsupported_cues"][0]["cue"] == "điều trị cùng"
    assert trace["status"] == "unsupported_relation"
    # The named entity stays a boosted seed because there is no target set to exclude it from.
    assert plan.seeds == ["viper"]
    assert trace["negation"] == {"cue": "ngoài", "applied": False, "reason": "no_targets"}


def test_trace_marks_applied_negation_and_folded_cues():
    p = pipeline()
    query = "sản phẩm khác của hãng làm tai nghe Kraken"
    trace = p._trace(p.plan(query, p.spotter.spot(query, None)), None)
    assert trace["negation"] == {"cue": "khác", "applied": True, "reason": None}
    assert trace["unsupported_cues"] == [] and trace["status"] == "expanded"
    folded = "thuoc cung hoat chat voi kraken"
    plan = p.plan(folded, p.spotter.spot(folded, None))
    assert [c["relation"] for c in plan.unsupported_cues] == ["HAS_INGREDIENT"]
    assert p._negation_trace(plan) is None


def test_merge_groups_counts_a_merged_entity_once():
    from types import SimpleNamespace as NS

    from visualseek_retrieval.pipeline import merge_groups

    def hit(pid, score):
        return NS(id=pid, score=score)

    groups = [
        NS(id="mx3", hits=[hit("a", 0.9), hit("b", 0.8)]),
        NS(id="ao2", hits=[hit("c", 0.85), hit("d", 0.7)]),  # merged into ao1
        NS(id="ao1", hits=[hit("c", 0.85), hit("e", 0.88)]),
        NS(id="viper", hits=[hit("f", 0.6)]),
    ]
    canonical = {"ao2": "ao1"}.get
    out = merge_groups(groups, lambda e: canonical(e, e), size=2)
    assert [h.id for h in out] == ["a", "b", "e", "c", "f"]
    # Target groups first; an image already taken does not fill a second slot.
    groups.append(NS(id="kraken", hits=[hit("a", 0.95), hit("g", 0.5)]))
    out = merge_groups(groups, lambda e: canonical(e, e), size=2, targets={"kraken", "ao1"})
    assert [h.id for h in out] == ["e", "c", "a", "g", "b", "f"]


def test_relation_without_other_products_returns_no_images():
    review = EntityReview(canonical_ids={"viper": "kraken"}, members={"kraken": ["viper"]})
    p = SearchPipeline(
        GRAPH,
        DENSE,
        encoder=type("E", (), {"encode": staticmethod(lambda texts: DENSE[:1])})(),
        client=None,  # any Qdrant call would fail: the search must stop before it
        review=review,
    )
    response = p.search("sản phẩm khác của hãng làm tai nghe Kraken")
    assert response["results"] == []
    assert response["trace"]["status"] == "no_target"
    assert response["trace"]["values"][0]["label"] == "Razer"


def test_merge_groups_and_points_break_rrf_ties_deterministically():
    from types import SimpleNamespace as NS

    from visualseek_retrieval.pipeline import _sort_tied_points, merge_groups

    def hit(pid, score, asset):
        return NS(id=pid, score=score, payload={"asset_id": asset})

    cosines = {"a1": 0.62, "a2": 0.78, "b1": 0.85}
    tie = lambda h: cosines.get(h.payload["asset_id"], 0.0)  # noqa: E731

    g_a = NS(id="ent_a", hits=[hit("p1", 0.5, "a1"), hit("p2", 0.5, "a2")])
    g_b = NS(id="ent_b", hits=[hit("p3", 0.5, "b1")])
    # Regardless of the order Qdrant returns tied groups/hits, the output order is identical.
    out_ab = merge_groups([g_a, g_b], str, size=2, tie_score=tie)
    out_ba = merge_groups([g_b, g_a], str, size=2, tie_score=tie)
    assert [h.payload["asset_id"] for h in out_ab] == ["b1", "a2", "a1"]
    assert [h.payload["asset_id"] for h in out_ba] == ["b1", "a2", "a1"]

    pts_1 = [hit("p1", 0.5, "a1"), hit("p3", 0.5, "b1"), hit("p9", 0.2, "z")]
    pts_2 = [hit("p3", 0.5, "b1"), hit("p1", 0.5, "a1"), hit("p9", 0.2, "z")]
    assert [p.payload["asset_id"] for p in _sort_tied_points(pts_1, tie)] == ["b1", "a1", "z"]
    assert [p.payload["asset_id"] for p in _sort_tied_points(pts_2, tie)] == ["b1", "a1", "z"]


def test_multi_brand_relation_narrows_each_anchor_brand_independently():
    graph = {
        "fingerprint": "test",
        "entities": [
            {
                "id": "eos",
                "name": "Canon EOS R5",
                "core": "Canon EOS R5",
                "brand_id": "brand:canon",
                "aliases": ["canon eos r5"],
            },
            {
                "id": "ixus",
                "name": "Canon IXUS 285",
                "core": "Canon IXUS 285",
                "brand_id": "brand:canon",
                "aliases": ["canon ixus 285"],
            },
            {
                "id": "toner",
                "name": "Hộp mực Canon 046",
                "core": "Hộp mực Canon 046",
                "brand_id": "brand:canon",
                "aliases": ["hop muc canon 046"],
            },
            {
                "id": "viper",
                "name": "Chuột Razer Viper",
                "core": "Chuột Razer Viper",
                "brand_id": "brand:razer",
                "aliases": ["chuot razer viper"],
            },
            {
                "id": "kraken",
                "name": "Tai nghe Razer Kraken",
                "core": "Tai nghe Razer Kraken",
                "brand_id": "brand:razer",
                "aliases": ["tai nghe razer kraken"],
            },
        ],
        "brands": [
            {"id": "brand:canon", "name": "Canon", "aliases": ["canon"]},
            {"id": "brand:razer", "name": "Razer", "aliases": ["razer"]},
        ],
        "edges": [
            {"src": "eos", "rel": "MADE_BY", "dst": "brand:canon"},
            {"src": "ixus", "rel": "MADE_BY", "dst": "brand:canon"},
            {"src": "toner", "rel": "MADE_BY", "dst": "brand:canon"},
            {"src": "viper", "rel": "MADE_BY", "dst": "brand:razer"},
            {"src": "kraken", "rel": "MADE_BY", "dst": "brand:razer"},
        ],
    }
    categories = {
        "category_names": {},
        "entities": {
            "eos": {"name": "Canon EOS R5", "product_type": "Máy ảnh mirrorless", "category": "c1"},
            "ixus": {"name": "Canon IXUS 285", "product_type": "Máy ảnh compact", "category": "c1"},
            "toner": {"name": "Hộp mực Canon 046", "product_type": "Hộp mực", "category": "c2"},
            "viper": {
                "name": "Chuột Razer Viper",
                "product_type": "Chuột gaming",
                "category": "c3",
            },
            "kraken": {
                "name": "Tai nghe Razer Kraken",
                "product_type": "Tai nghe",
                "category": "c4",
            },
        },
    }
    p = SearchPipeline(graph, np.eye(5, dtype=np.float32), None, None, categories=categories)
    query = "máy ảnh khác của hãng làm Canon EOS R5 và Chuột Razer Viper"
    planned = p.plan(query, p.spotter.spot(query, None))
    assert planned.hops == ["ixus"]
    by_brand = {item["brand"]: item["status"] for item in planned.type_requests}
    assert by_brand == {"Canon": "filtered", "Razer": "absent"}


def test_spotting_matches_tokens_split_by_unicode_marks_and_checks_tones():
    graph = {
        "fingerprint": "test",
        "entities": [
            {
                "id": "flix",
                "name": "Flixonase 50µg",
                "core": "Flixonase 50µg",
                "brand_id": None,
                "aliases": ["flixonase 50 g"],
            },
            {
                "id": "chay_ug",
                "name": "Bánh chay 50µg",
                "core": "Bánh chay 50µg",
                "brand_id": None,
                "aliases": ["banh chay 50 g"],
            },
        ],
        "brands": [],
        "edges": [],
    }
    spotter = EntitySpotter(graph, np.eye(2, dtype=np.float32))
    assert spotter.spot("thuốc xịt Flixonase 50µg", None).entities == ["flix"]
    assert spotter.spot("flixonase 50 g", None).entities == ["flix"]
    assert spotter.spot("bánh chay 50µg", None).entities == ["chay_ug"]
    assert spotter.spot("bánh chày 50µg", None).entities == []


def test_lexical_document_vector_handles_zero_avg_length(caplog):
    doc = lexical.document_vector("thuốc giảm đau hạ sốt", avg_length=0.0)
    assert len(doc.indices) > 0 and all(v > 0 for v in doc.values)
    assert "avg_doc_tokens" in caplog.text  # said out loud, not silently replaced


def _ranked_ungrouped(points: list) -> list[str]:
    """Asset ids ``_rank`` returns for an ungrouped query that names the Kraken, against a
    client that returns ``points`` (cut to the requested limit, as Qdrant does)."""
    from types import SimpleNamespace as NS

    from visualseek_retrieval.pipeline import Plan

    p = pipeline()
    p.client = NS(query_points=lambda _name, limit, **_: NS(points=points[:limit]))
    cosines = {point.payload["asset_id"]: point.cosine for point in points}
    out = p._rank(
        Plan(seeds=["kraken"], intents=1),
        False,
        {},
        tie_score=lambda hit: cosines[hit.payload["asset_id"]],
    )
    return [hit.payload["asset_id"] for hit in out]


def _point(asset: str, entity: str, score: float, cosine: float = 0.0):
    from types import SimpleNamespace as NS

    payload = {"asset_id": asset, "entity_ids": [entity], "categories": []}
    return NS(id=asset, score=score, cosine=cosine, payload=payload)


def test_ungrouped_ranking_never_fills_from_below_the_cut():
    # Two Kraken images in the top 10; more of them only below it.
    top = [_point(f"k{i}", "kraken", 1.0 - i / 100) for i in range(2)]
    top += [_point(f"o{i}", "viper", 0.9 - i / 100) for i in range(8)]
    below = [_point(f"deep{i}", "kraken", 0.5 - i / 100) for i in range(10)]
    assert _ranked_ungrouped(top + below) == ["k0", "k1"]


def test_ungrouped_ranking_settles_ties_at_the_cut_by_cosine():
    head = [_point(f"k{i}", "kraken", 1.0 - i / 100) for i in range(9)]
    low = _point("tie_low", "kraken", 0.5, cosine=0.2)
    high = _point("tie_high", "kraken", 0.5, cosine=0.8)
    # Whichever tied image Qdrant lists first, the same one makes the last slot.
    for tied in ([low, high], [high, low]):
        assert _ranked_ungrouped(head + tied)[-1] == "tie_high"


def test_product_ranking_groups_one_flat_reply_the_same_way_every_time():
    """The drug section groups the products itself: ``query_points_groups`` ranks each of its
    several requests apart, so its RRF scores do not compare and change between calls."""
    from types import SimpleNamespace as NS

    from visualseek_retrieval.pipeline import Plan

    request = build_request(
        [0.0] * 6,
        lexical.query_vector("kraken"),
        EntityBoosts(hops=["mx3"], w_hop=1.0),
        depth=100,
    )
    # Three images tie; the target's only image scores below them.
    points = [
        _point("a1", "kraken", 0.5, cosine=0.3),
        _point("a2", "kraken", 0.5, cosine=0.9),
        _point("b1", "viper", 0.5, cosine=0.6),
        _point("a3", "kraken", 0.4),
        _point("a4", "kraken", 0.3),
        _point("t1", "mx3", 0.2),
    ]
    cosines = {point.payload["asset_id"]: point.cosine for point in points}
    calls = []

    def reply(order):
        def query_points(_name, **kwargs):
            calls.append(kwargs)
            return NS(points=order)

        p = pipeline()
        # No query_points_groups: calling it fails the test.
        p.client = NS(query_points=query_points)
        out = p._rank_products(
            Plan(),
            request,
            products=10,
            per_product=3,
            tie_score=lambda hit: cosines[hit.payload["asset_id"]],
        )
        return [hit.payload["asset_id"] for hit in out]

    assert reply(points) == reply([points[i] for i in (2, 0, 1, 3, 4, 5)])
    # Best product first with at most per_product images, the next product after it.
    assert reply(points) == ["a2", "a1", "a3", "b1", "t1"]
    # Every candidate comes back: neither the reply nor the fused prefetch cuts through ties.
    channels = request["prefetch"][0].prefetch
    pool = sum(channel.limit for channel in channels)
    assert calls[0]["limit"] == pool and calls[0]["prefetch"][0].limit == pool
    assert request["prefetch"][0].limit == 200  # the caller's request is left as it was


def test_product_ranking_puts_graph_targets_first():
    from types import SimpleNamespace as NS

    from visualseek_retrieval.pipeline import Plan

    request = build_request([0.0] * 6, lexical.query_vector("kraken"), EntityBoosts(), depth=100)
    points = [_point("a1", "kraken", 0.9), _point("t1", "mx3", 0.2)]
    p = pipeline()
    p.client = NS(query_points=lambda _name, **_: NS(points=points))
    out = p._rank_products(Plan(hops=["mx3"]), request, products=10, per_product=3)
    # A relation query shows only its targets.
    assert [hit.payload["asset_id"] for hit in out] == ["t1"]


def _grouped_run(flat: bool, points: list, plan, refill: list | None = None):
    """Ranking of a grouped (hop) query, with a fake Qdrant that groups ``points`` itself.
    ``refill`` answers a flat query limited to some groups (default: ``points`` again)."""
    from types import SimpleNamespace as NS

    from visualseek_retrieval.pipeline import group_by_entity

    request = build_request(
        [0.0] * 6,
        lexical.query_vector("chuot"),
        EntityBoosts(hops=["mx3", "viper"], w_hop=1.0),
        depth=100,
    )
    calls = []

    def query_points(_name, **kwargs):
        calls.append(("flat", kwargs))
        return NS(points=points if len(calls) == 1 or refill is None else refill)

    def query_points_groups(_name, **kwargs):
        calls.append(("groups", kwargs))
        groups = group_by_entity(points, kwargs["group_size"], key=kwargs["group_by"])
        return NS(groups=groups[: kwargs["limit"]])

    p = pipeline()
    p.settings.flat_groups = flat
    p.client = NS(query_points=query_points, query_points_groups=query_points_groups)
    out = p._rank(plan, True, request)
    return [hit.payload["asset_id"] for hit in out], calls, request


def test_grouped_ranking_groups_one_flat_reply_like_qdrant():
    from visualseek_retrieval.pipeline import Plan

    points = [
        _point("k1", "kraken", 0.9),
        _point("v1", "viper", 0.8),
        _point("m1", "mx3", 0.7),
        _point("v2", "viper", 0.6),
        _point("m2", "mx3", 0.5),
        _point("m3", "mx3", 0.4),
    ]
    plan = Plan(hops=["mx3", "viper"])
    flat, calls, request = _grouped_run(True, points, plan)
    qdrant, _, _ = _grouped_run(False, points, plan)
    assert flat == qdrant
    # Flat queries only; the first keeps the fused cut after the channels.
    assert {kind for kind, _ in calls} == {"flat"}
    kind, kwargs = calls[0]
    assert kwargs["prefetch"][0].limit == request["prefetch"][0].limit == 200
    pool = sum(channel.limit for channel in request["prefetch"][0].prefetch)
    assert kwargs["limit"] == pool


def test_grouped_ranking_fills_short_groups_from_a_query_limited_to_them():
    from visualseek_retrieval.pipeline import Plan

    points = [
        _point("k1", "kraken", 0.9),
        _point("v1", "viper", 0.8),
        _point("m1", "mx3", 0.7),
    ]
    refill = [
        _point("v1", "viper", 0.5),
        _point("v2", "viper", 0.4),
        _point("m2", "mx3", 0.3),
    ]
    out, calls, _ = _grouped_run(True, points, Plan(hops=["mx3", "viper"]), refill=refill)
    # The targets' groups take their extra images; their order is the first query's.
    assert out == ["v1", "v2", "m1", "m2"]
    assert len(calls) == 2
    scope = calls[1][1]["query_filter"].must[-1].must[0]
    assert scope.key == "entity_ids"
    assert sorted(scope.match.any) == ["kraken", "mx3", "viper"]


def test_grouped_ranking_skips_the_refill_when_groups_are_full():
    from visualseek_retrieval.pipeline import Plan

    points = [_point(f"v{i}", "viper", 0.9 - i / 100) for i in range(5)]
    points += [_point(f"m{i}", "mx3", 0.5 - i / 100) for i in range(5)]
    _, calls, _ = _grouped_run(True, points, Plan(hops=["mx3", "viper"]))
    assert len(calls) == 1


def test_grouped_ranking_can_still_use_qdrant_groups():
    from visualseek_retrieval.pipeline import Plan

    points = [_point("m1", "mx3", 0.7), _point("v1", "viper", 0.6)]
    _, calls, _ = _grouped_run(False, points, Plan(hops=["mx3", "viper"]))
    assert [kind for kind, _ in calls] == ["groups"]


def test_category_groups_group_by_payload_categories():
    from types import SimpleNamespace as NS

    from visualseek_retrieval.pipeline import group_by_entity

    points = [
        NS(id="a", score=0.9, payload={"asset_id": "a", "categories": ["tent", "camp"]}),
        NS(id="b", score=0.8, payload={"asset_id": "b", "categories": ["car"]}),
        NS(id="c", score=0.7, payload={"asset_id": "c", "categories": ["tent"]}),
    ]
    groups = group_by_entity(points, 1, key="categories")
    assert [(g.id, [h.id for h in g.hits]) for g in groups] == [
        ("tent", ["a"]),
        ("camp", ["a"]),
        ("car", ["b"]),
    ]


def test_similarity_encodes_no_image_query_the_search_did_not_need():
    from types import SimpleNamespace as NS

    calls = []

    def encode(texts):
        calls.append(texts)
        return np.array([[0.0, 1.0]], dtype=np.float32)

    p = pipeline()
    p.image_encoder = NS(encode=encode)
    p.fusion = NS(
        row={"a": 0, "b": 1},
        doc=np.array([[1.0, 0.0], [0.6, 0.8]], dtype=np.float32),
        img=np.array([[0.0, 1.0], [1.0, 0.0]], dtype=np.float32),
    )
    hits = [{"asset_id": "a"}, {"asset_id": "b"}]
    p._attach_similarity("q", np.array([1.0, 0.0], dtype=np.float32), None, hits)
    assert not calls
    assert [h["similarity"] for h in hits] == [
        {"text": 1.0, "image": None},
        {"text": 0.6, "image": None},
    ]
    # A search that used visual fusion already has the vector.
    p._attach_similarity("q", np.array([1.0, 0.0], dtype=np.float32), np.array([0.0, 1.0]), hits)
    assert not calls and [h["similarity"]["image"] for h in hits] == [1.0, 0.0]
    # Asked for later, when someone opens a result.
    assert p.image_similarity("q", ["a", "b", "gone"]) == {"a": 1.0, "b": 0.0, "gone": None}
    assert calls == [["q"]]
