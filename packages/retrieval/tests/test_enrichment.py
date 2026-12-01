import numpy as np

from visualseek_retrieval.pipeline import SearchPipeline
from visualseek_retrieval.text import normalize

ENRICHED_GRAPH = {
    "fingerprint": "test-enriched",
    "entities": [
        {
            "id": "famo",
            "name": "Famotidin Stada 40",
            "core": "Famotidin Stada 40",
            "brand_id": "brand:stada",
            "aliases": ["famotidin stada 40"],
        },
        {
            "id": "nexium",
            "name": "Nexium Mups 20mg",
            "core": "Nexium Mups 20mg",
            "brand_id": "brand:astrazeneca",
            "aliases": ["nexium", "nexium mups 20mg"],
        },
        {
            "id": "panadol",
            "name": "Panadol Extra",
            "core": "Panadol Extra",
            "brand_id": "brand:gsk",
            "aliases": ["panadol", "panadol extra"],
        },
        {
            "id": "efferalgan",
            "name": "Efferalgan 500mg",
            "core": "Efferalgan 500mg",
            "brand_id": "brand:upsa",
            "aliases": ["efferalgan", "efferalgan 500mg"],
        },
        {
            "id": "piston_ab",
            "name": "Piston Honda Air Blade 125",
            "core": "Piston Honda Air Blade 125",
            "brand_id": "brand:honda",
            "aliases": ["piston honda air blade 125"],
        },
        {
            "id": "noi_ab",
            "name": "Bộ nồi Honda Air Blade genuine",
            "core": "Bộ nồi Honda Air Blade genuine",
            "brand_id": "brand:honda",
            "aliases": ["bo noi honda air blade genuine"],
        },
        {
            "id": "dinh_dong",
            "name": "Đỉnh đồng thờ cúng",
            "core": "Đỉnh đồng thờ cúng",
            "brand_id": None,
            "aliases": ["dinh dong tho cung"],
        },
        {
            "id": "lu_dat",
            "name": "Lư hương đất nung",
            "core": "Lư hương đất nung",
            "brand_id": None,
            "aliases": ["lu huong dat nung"],
        },
        {
            "id": "tuong_phat",
            "name": "Tượng Phật Thích Ca",
            "core": "Tượng Phật Thích Ca",
            "brand_id": None,
            "aliases": ["tuong phat thich ca"],
        },
    ],
    "brands": [
        {"id": "brand:stada", "name": "Stada", "aliases": ["stada"]},
        {"id": "brand:astrazeneca", "name": "AstraZeneca", "aliases": ["astrazeneca"]},
        {"id": "brand:gsk", "name": "GSK", "aliases": ["gsk"]},
        {"id": "brand:upsa", "name": "UPSA", "aliases": ["upsa"]},
        {"id": "brand:honda", "name": "Honda", "aliases": ["honda"]},
    ],
    "edges": [
        {"src": "famo", "rel": "MADE_BY", "dst": "brand:stada"},
        {"src": "nexium", "rel": "MADE_BY", "dst": "brand:astrazeneca"},
        {"src": "panadol", "rel": "MADE_BY", "dst": "brand:gsk"},
        {"src": "efferalgan", "rel": "MADE_BY", "dst": "brand:upsa"},
        {"src": "piston_ab", "rel": "MADE_BY", "dst": "brand:honda"},
        {"src": "noi_ab", "rel": "MADE_BY", "dst": "brand:honda"},
    ],
}

ENRICHED_CATEGORIES = {
    "category_names": {
        "drug.oral": "Tân dược dạng uống",
        "moto.parts": "Phụ tùng xe máy",
        "culture.worship": "Đồ thờ cúng",
        "culture.statue_fengshui": "Tượng & vật phong thủy",
    },
    "entities": {
        "famo": {
            "name": "Famotidin Stada 40",
            "category": "drug.oral",
            "category_l1": "drug",
            "product_type": "Thuốc đau dạ dày",
            "treats": ["dạ dày"],
            "ingredients": ["Famotidin"],
        },
        "nexium": {
            "name": "Nexium Mups 20mg",
            "category": "drug.oral",
            "category_l1": "drug",
            "product_type": "Thuốc trào ngược dạ dày",
            "treats": ["dạ dày"],
            "ingredients": ["Esomeprazol"],
        },
        "panadol": {
            "name": "Panadol Extra",
            "category": "drug.oral",
            "category_l1": "drug",
            "product_type": "Thuốc giảm đau hạ sốt",
            "treats": ["giảm đau hạ sốt"],
            "ingredients": ["Paracetamol"],
        },
        "efferalgan": {
            "name": "Efferalgan 500mg",
            "category": "drug.oral",
            "category_l1": "drug",
            "product_type": "Thuốc giảm đau hạ sốt",
            "treats": ["giảm đau hạ sốt"],
            "ingredients": ["Paracetamol"],
        },
        "piston_ab": {
            "name": "Piston Honda Air Blade 125",
            "category": "moto.parts",
            "category_l1": "moto",
            "product_type": "Piston xe máy",
            "fits": ["Honda Air Blade"],
        },
        "noi_ab": {
            "name": "Bộ nồi Honda Air Blade genuine",
            "category": "moto.parts",
            "category_l1": "moto",
            "product_type": "Bộ nồi xe máy",
            "fits": ["Honda Air Blade"],
        },
        "dinh_dong": {
            "name": "Đỉnh đồng thờ cúng",
            "category": "culture.worship",
            "category_l1": "culture",
            "product_type": "Đỉnh đồng thờ cúng",
            "material": "đồng",
        },
        "lu_dat": {
            "name": "Lư hương đất nung",
            "category": "culture.worship",
            "category_l1": "culture",
            "product_type": "Lư hương",
            "material": "gốm sứ",
        },
        "tuong_phat": {
            "name": "Tượng Phật Thích Ca",
            "category": "culture.statue_fengshui",
            "category_l1": "culture",
            "product_type": "Tượng Phật",
        },
    },
}

DENSE = np.eye(len(ENRICHED_GRAPH["entities"]), dtype=np.float32)


def enriched_pipeline() -> SearchPipeline:
    return SearchPipeline(
        ENRICHED_GRAPH, DENSE, encoder=None, client=None, categories=ENRICHED_CATEGORIES
    )


def test_treats_relation_expands_stomach_drugs_and_excludes_anchor():
    p = enriched_pipeline()
    query = "thuốc khác chữa cùng bệnh với Famotidin"
    plan = p.plan(query, p.spotter.spot(query, None))
    trace = p._trace(plan, None)
    assert plan.relation and plan.relation_name == "TREATS" and plan.negation
    assert plan.anchors == ["famo"]
    assert plan.hops == ["nexium"]
    assert trace["relation"] == "TREATS" and trace["status"] == "expanded"
    assert trace["values"][0]["id"] == "purpose:da-day"
    assert trace["values"][0]["kind"] == "Purpose"
    assert trace["unsupported_cues"] == []


def test_has_ingredient_relation_expands_same_active_ingredient():
    p = enriched_pipeline()
    query = "thuốc khác cùng hoạt chất với Panadol"
    plan = p.plan(query, p.spotter.spot(query, None))
    trace = p._trace(plan, None)
    assert plan.relation and plan.relation_name == "HAS_INGREDIENT" and plan.negation
    assert plan.anchors == ["panadol"]
    assert plan.hops == ["efferalgan"]
    assert trace["relation"] == "HAS_INGREDIENT"
    assert trace["values"][0]["id"] == "ingredient:paracetamol"
    assert trace["values"][0]["kind"] == "Ingredient"


def test_fits_relation_resolves_parts_fitting_vehicle_model():
    p = enriched_pipeline()
    query = "phụ tùng lắp được cho xe Honda Air Blade"
    plan = p.plan(query, p.spotter.spot(query, None))
    trace = p._trace(plan, None)
    assert plan.relation and plan.relation_name == "FITS"
    assert set(plan.hops) == {"piston_ab", "noi_ab"}
    assert trace["relation"] == "FITS"
    assert trace["values"][0]["id"] == "model:honda-air-blade"
    assert trace["values"][0]["kind"] == "TargetModel"


def test_material_constraint_penalises_conflicting_materials_in_category_segment():
    p = enriched_pipeline()
    query = "tượng phật phong thủy và đồ thờ cúng bằng đồng"
    plan = p.plan(query, p.spotter.spot(query, None))
    assert plan.category_groups == ["culture.statue_fengshui", "culture.worship"]
    assert "lu_dat" in plan.anchors
    assert "dinh_dong" not in plan.anchors


def _scoped_pipeline() -> SearchPipeline:
    def entity(eid: str, name: str) -> dict:
        folded = normalize(name)
        return {"id": eid, "name": name, "core": name, "brand_id": None, "aliases": [folded]}

    def info(category: str, ptype: str, **extra) -> dict:
        return {
            "name": ptype,
            "category": category,
            "category_l1": category.split(".")[0],
            "product_type": ptype,
            **extra,
        }

    ids = {
        "americano": ("Americano Starbucks", info("food.coffee_tea", "Cà phê pha sẵn")),
        "latte": ("Latte Highlands", info("food.coffee_tea", "Cà phê pha sẵn")),
        "scrub": ("Scrub Cocoon", info("beauty.skincare", "Tẩy da chết")),
        "quao": ("Gốm Quao", info("culture.craft", "Gốm thủ công", origin="Bến Tre")),
        "keo": ("Kẹo gừng Thành Long", info("food.cake_snack", "Đặc sản kẹo", origin="Bến Tre")),
        "becolugel": ("Becolugel", info("drug.oral", "Thuốc dạ dày", origin="Bến Tre")),
        "ngong": ("Ngỗng Rheinland", info("food.dish", "Món ngỗng", origin="Đức")),
        "wurst": ("Bratwurst Đức", info("food.dish", "Món xúc xích", origin="Đức")),
        "vali": ("Vali Samsonite", info("fashion.bags", "Vali kéo", origin="Đức")),
    }
    for key in ("americano", "latte", "scrub"):
        ids[key][1]["ingredients"] = ["Cà phê"]
    graph = {
        "fingerprint": "test-scoped",
        "entities": [entity(k, v[0]) for k, v in ids.items()],
        "brands": [],
        "edges": [],
    }
    categories = {
        "category_names": {v[1]["category"]: v[1]["category"] for v in ids.values()},
        "entities": {k: v[1] for k, v in ids.items()},
    }
    return SearchPipeline(
        graph, np.eye(len(ids), dtype=np.float32), encoder=None, client=None, categories=categories
    )


def _hops(query: str) -> tuple[SearchPipeline, object]:
    p = _scoped_pipeline()
    return p, p.plan(query, p.spotter.spot(query, None))


def test_ingredient_relation_stays_in_the_anchors_category():
    _, plan = _hops("món khác cùng thành phần với Americano Starbucks")
    assert plan.relation_name == "HAS_INGREDIENT"
    assert plan.hops == ["latte"]  # the body scrub shares "cà phê" but is not a dish


def test_origin_relation_takes_the_category_the_query_names():
    _, plan = _hops("đặc sản khác cùng vùng với Gốm Quao")
    assert plan.relation_name == "ORIGIN"
    assert plan.hops == ["keo"]  # not the craft itself, and not the drug of a Bến Tre firm


def test_region_cue_does_not_expand_over_a_country():
    _, region = _hops("món khác cùng vùng với Ngỗng Rheinland")
    assert region.relation_name != "ORIGIN"
    _, origin = _hops("món khác cùng xuất xứ với Ngỗng Rheinland")
    assert origin.relation_name == "ORIGIN"
    assert origin.hops == ["wurst"]  # the suitcase is German too, but not a dish


def test_purpose_buckets_keep_cancer_out_of_organ_buckets():
    from visualseek_retrieval.enrichment import purpose_buckets

    assert purpose_buckets(["viêm loét dạ dày"]) == ["dạ dày"]
    assert purpose_buckets(["ung thư dạ dày", "ung thư vú"]) == []


def test_a_bucket_never_says_more_than_the_labels_do():
    from visualseek_retrieval.enrichment import purpose_buckets

    assert purpose_buckets(["giảm đau", "gây mê"]) == []
    assert purpose_buckets(["giảm đau", "hạ sốt"]) == ["giảm đau hạ sốt"]
    assert purpose_buckets(["hạ đường huyết"]) == []
    assert purpose_buckets(["bệnh thận do đái tháo đường"]) == []
    assert purpose_buckets(["đái tháo đường type 2"]) == ["tiểu đường"]
    assert purpose_buckets(["trầm cảm", "rối loạn lo âu", "động kinh"]) == []
    assert purpose_buckets(["khó ngủ", "mất ngủ"]) == ["an thần"]
    assert "kháng sinh" not in purpose_buckets(["sát khuẩn", "nhiễm khuẩn"])
    assert purpose_buckets(["nhiễm khuẩn"]) == ["kháng sinh"]


def test_loading_gives_a_cancer_label_no_organ_bucket():
    from visualseek_retrieval.enrichment import RelationIndex

    graph = {"entities": [{"id": "drug", "name": "Docetaxel"}], "edges": []}
    categories = {
        "entities": {
            "drug": {
                "category": "drug.injection",
                "category_l1": "drug",
                "treats": ["ung thư dạ dày"],
                "source": "gemini",
            }
        },
    }

    index = RelationIndex.build(graph, categories, None)

    labels = [index.nodes[v]["label"] for v in index.values_of("TREATS", ["drug"])]
    assert labels == ["ung thư dạ dày"]


def test_origin_province_is_kept_for_specialties_only():
    from visualseek_retrieval.enrichment import origin_allowed, place_scope

    assert origin_allowed("Bến Tre", "food") and origin_allowed("Bát Tràng", "culture")
    assert not origin_allowed("Bến Tre", "drug")  # the manufacturer's address
    assert origin_allowed("Ấn Độ", "drug") and place_scope("Ấn Độ") == "country"
    assert not origin_allowed("", "food")


def _place_pipeline() -> SearchPipeline:
    def entity(eid: str, name: str) -> dict:
        folded = normalize(name)
        return {"id": eid, "name": name, "core": name, "brand_id": None, "aliases": [folded]}

    def info(category: str, ptype: str, origin: str) -> dict:
        return {
            "name": ptype,
            "category": category,
            "category_l1": category.split(".")[0],
            "product_type": ptype,
            "origin": origin,
        }

    ids = {
        "keo": ("Kẹo gừng Thành Long", info("food.cake_snack", "Đặc sản kẹo", "Bến Tre")),
        "dua": ("Dừa sấy giòn", info("food.cake_snack", "Dừa sấy", "Bến Tre")),
        "quao": ("Gốm Quao", info("culture.craft", "Gốm thủ công", "Bến Tre")),
        "pha": ("Phà Hưng Phong Bến Tre", info("other.place", "Bến phà", "Bến Tre")),
        "bat_trang": ("Bình gốm men rạn", info("culture.craft", "Bình gốm", "Bát Tràng")),
        "chu_dau": ("Gốm Chu Đậu men lam", info("culture.craft", "Gốm men lam", "Chu Đậu")),
        "da_nang": ("Tượng Shiva Phong Lệ", info("culture.statue_fengshui", "Tượng đá", "Đà Nẵng")),
        "mien_bac": ("Cà pháo muối xổi", info("food.packaged", "Cà muối", "miền Bắc")),
        "xi_ga": ("Xì gà Cohiba", info("food.packaged", "Xì gà", "Cuba")),
        "ngong": ("Ngỗng Rheinland", info("food.dish", "Món ngỗng", "Đức")),
    }
    graph = {
        "fingerprint": "test-places",
        "entities": [entity(k, v[0]) for k, v in ids.items()],
        "brands": [],
        "edges": [],
    }
    categories = {
        "category_names": {v[1]["category"]: v[1]["category"] for v in ids.values()},
        "entities": {k: v[1] for k, v in ids.items()},
    }
    return SearchPipeline(
        graph, np.eye(len(ids), dtype=np.float32), encoder=None, client=None, categories=categories
    )


def _place_plan(query: str) -> tuple[SearchPipeline, object]:
    p = _place_pipeline()
    return p, p.plan(query, p.spotter.spot(query, None))


def test_place_query_returns_only_the_products_of_that_place_and_kind():
    p, plan = _place_plan("đặc sản Bến Tre")
    assert plan.relation_name == "ORIGIN" and plan.value_ids == ["place:ben-tre"]
    assert set(plan.hops) == {"keo", "dua"}  # not the craft, not the ferry, not other places
    assert plan.origin_ids == [] and plan.anchors == [] and not plan.negation
    trace = p._trace(plan, None)
    assert trace["status"] == "expanded" and trace["mode"] == "value_filter"
    assert trace["origins"] == [] and trace["values"][0]["label"] == "Bến Tre"


def test_place_query_accepts_an_unaccented_spelling():
    _, plan = _place_plan("dac san ben tre")
    assert plan.relation_name == "ORIGIN" and set(plan.hops) == {"keo", "dua"}
    _, mixed = _place_plan("đặc sản ben tre")
    assert set(mixed.hops) == {"keo", "dua"}


def test_place_alone_returns_every_product_of_the_place():
    _, plan = _place_plan("Bến Tre")
    assert set(plan.hops) == {"keo", "dua", "quao", "pha"}


def test_place_with_a_class_noun_keeps_only_that_kind_of_goods():
    _, plan = _place_plan("gốm Bát Tràng")  # "gốm" is a category cue of the lexicon
    assert plan.relation_name == "ORIGIN" and plan.hops == ["bat_trang"]
    _, filler = _place_plan("đặc sản nổi tiếng ở Bến Tre")
    assert set(filler.hops) == {"keo", "dua"}


def test_a_place_that_is_only_incidental_is_not_a_place_query():
    # Out-of-scope probes and page titles: the words besides the place ask for something else.
    for query in (
        "kết quả xổ số miền Bắc",
        "dự báo thời tiết Đà Nẵng ngày mai",
        "Trải nghiệm du thuyền sông Bến Tre đẳng cấp bậc nhất",
        "Mặt Trống Đồng Đông Sơn Treo Tường",
    ):
        _, plan = _place_plan(query)
        assert plan.relation_name != "ORIGIN" and plan.value_ids == [], query


def test_place_with_nothing_of_the_asked_kind_falls_back_to_content_search():
    _, plan = _place_plan("đặc sản Bát Tràng")  # Bát Tràng only has a craft
    assert not plan.relation and plan.hops == [] and plan.value_ids == []


def test_a_place_outside_vietnam_is_never_a_place_query():
    from visualseek_retrieval.enrichment import is_vietnamese_place

    p = _place_pipeline()
    for query in ("đặc sản Cuba", "món ăn Đức", "xì gà Cuba"):
        assert p.enrichment.resolve_places_from_query(query)[0] == []
        assert p.plan(query, p.spotter.spot(query, None)).relation_name != "ORIGIN"
    assert not any(is_vietnamese_place(x) for x in ("Cuba", "USA", "Milan", "Đức", "Nhật Bản"))
    assert all(is_vietnamese_place(x) for x in ("Bến Tre", "Hà Nội", "Huế", "Bát Tràng"))


def test_origin_wording_does_not_block_a_place_query():
    for query in (
        "sản phẩm xuất xứ từ Bến Tre",
        "sản phẩm có nguồn gốc từ Bến Tre",
        "sản phẩm xuất sứ Bến Tre",
        "san pham xuat xu ben tre",
        "hàng sản xuất tại Bến Tre",
    ):
        _, plan = _place_plan(query)
        assert plan.relation_name == "ORIGIN" and plan.value_ids == ["place:ben-tre"], query
        assert set(plan.hops) >= {"keo", "dua"}, query
    _, food = _place_plan("đặc sản xuất xứ từ Bến Tre")
    assert set(food.hops) == {"keo", "dua"}


def test_origin_wording_does_not_open_the_place_gate_to_other_questions():
    for query in (
        "giấy chứng nhận xuất xứ Bến Tre",
        "nguồn gốc lễ hội Bến Tre",
        "bộ nguồn Bến Tre",  # "nguồn" alone is a power supply, not an origin
        "góc học tập Bến Tre",
    ):
        _, plan = _place_plan(query)
        assert plan.relation_name != "ORIGIN" and plan.value_ids == [], query


def test_a_country_is_a_place_only_when_stated_as_the_origin():
    for query, product in (
        ("sản phẩm xuất xứ từ Đức", "ngong"),
        ("san pham xuat xu duc", "ngong"),
        ("hàng có nguồn gốc Cuba", "xi_ga"),
        ("sản phẩm nhập khẩu từ nước Đức", "ngong"),
    ):
        _, plan = _place_plan(query)
        assert plan.relation_name == "ORIGIN" and plan.hops == [product], query
    for query in (
        "sản phẩm Đức",
        "vé máy bay đi Cuba",
        "xuất xứ rõ ràng, món ăn Đức",  # the country does not follow the wording
        "thủ tục xin giấy xuất xứ Cuba",  # asks for something else than goods
    ):
        _, plan = _place_plan(query)
        assert plan.relation_name != "ORIGIN" and plan.value_ids == [], query


def test_a_vietnamese_place_is_not_mistaken_for_a_country_alias():
    from visualseek_retrieval.enrichment import RelationIndex

    idx = RelationIndex()
    idx.add_edge("ORIGIN", "a", "place:thai-lan", "Thái Lan")
    idx.add_edge("ORIGIN", "b", "place:thai-nguyen", "Thái Nguyên")
    idx.index_places()
    assert idx.resolve_stated_countries("chè xuất xứ Thái Nguyên")[0] == []
    assert idx.resolve_stated_countries("chè xuất xứ Thái")[0] == ["place:thai-lan"]


def test_the_origin_of_a_named_product_is_answered_from_the_graph():
    p = _place_pipeline()

    def answer(query: str) -> dict | None:
        return p.origin_answer(query, p.plan(query, p.spotter.spot(query, None)))

    for query in (
        "Kẹo gừng Thành Long xuất xứ ở đâu",
        "nguồn gốc của Kẹo gừng Thành Long",
        "Kẹo gừng Thành Long xuất xứ",
        "keo gung thanh long xuat su nuoc nao",
        "Kẹo gừng Thành Long là đặc sản vùng nào?",
        "Kẹo gừng Thành Long sản xuất ở đâu",
    ):
        got = answer(query)
        assert got is not None, query
        assert [o["label"] for o in got["products"][0]["origins"]] == ["Bến Tre"], query
        assert got["products"][0]["reviewed"] is False
    for query in (
        "Kẹo gừng Thành Long",
        "Kẹo gừng Thành Long xuất xứ Bến Tre",  # states an origin, asks nothing
        "sản phẩm cùng xuất xứ với Kẹo gừng Thành Long",
        "nguồn gốc loài người",
        "đặc sản Bến Tre",
    ):
        assert answer(query) is None, query


def test_a_product_named_with_its_place_is_not_a_place_query():
    _, plan = _place_plan("Phà Hưng Phong Bến Tre")
    assert plan.seeds == ["pha"] and plan.relation_name != "ORIGIN"


def test_longest_place_name_wins_and_the_rest_is_kept():
    from visualseek_retrieval.enrichment import RelationIndex

    idx = RelationIndex()
    for entity_id, label in (("a", "Miền Tây"), ("b", "Miền Tây Nam Bộ")):
        idx.add_edge("ORIGIN", entity_id, f"place:{normalize(label).replace(' ', '-')}", label)
    idx.index_places()
    nodes, rest = idx.resolve_places_from_query("đặc sản miền tây nam bộ")
    assert nodes == ["place:mien-tay-nam-bo"] and rest == "đặc sản"


def test_only_a_person_makes_a_relation_reviewed():
    from visualseek_retrieval.enrichment import RelationIndex

    graph = {"entities": [{"id": "a", "name": "Thuốc A"}], "edges": []}
    categories = {
        # "human" here is the category review: it never checked purposes or ingredients.
        "entities": {"a": {"category": "drug.oral", "category_l1": "drug", "source": "human"}},
        "purposes": {"purpose:ho": "ho", "purpose:sot": "hạ sốt", "purpose:cum": "cúm"},
        "ingredients": {"ingredient:x": "x"},
        "category_names": {"drug.oral": "Thuốc uống"},
        "edges": [
            {"src": "a", "rel": "TREATS", "dst": "purpose:ho", "source": "gemini"},
            {"src": "a", "rel": "TREATS", "dst": "purpose:sot", "source": "admin"},
            {
                "src": "a",
                "rel": "TREATS",
                "dst": "purpose:cum",
                "source": "gemini",
                "reviewed": True,
            },
            {"src": "a", "rel": "HAS_INGREDIENT", "dst": "ingredient:x", "source": "gemini"},
            {"src": "a", "rel": "IS_A", "dst": "category:drug.oral"},
        ],
    }

    edges = RelationIndex.build(graph, categories, None).edges

    assert not edges["TREATS", "a", "purpose:ho"]["reviewed"]
    assert not edges["HAS_INGREDIENT", "a", "ingredient:x"]["reviewed"]
    assert edges["TREATS", "a", "purpose:sot"]["reviewed"]
    assert edges["TREATS", "a", "purpose:cum"]["reviewed"]
    assert edges["IS_A", "a", "category:drug.oral"]["reviewed"]
    # No score was measured for these edges, so none is shown.
    assert edges["TREATS", "a", "purpose:ho"]["confidence"] is None


def test_vietnamese_salt_and_spelling_normalization_for_ingredients():
    from visualseek_retrieval.enrichment import normalize_ingredient

    assert normalize_ingredient("Fexofenadin hydrochlorid") == "Fexofenadin"
    assert normalize_ingredient("Losartan Kali") == "Losartan"
    assert normalize_ingredient("Amoxicilin") == "Amoxicillin"
    assert normalize_ingredient("Spyramycin") == "Spiramycin"
    assert normalize_ingredient("Aciclovir") == "Acyclovir"
    assert normalize_ingredient("Acetaminophen") == "Paracetamol"
    # Inorganic salts keep their cation + anion intact.
    assert normalize_ingredient("Natri clorid") == "Natri clorid"
    assert normalize_ingredient("Kali clorid") == "Kali clorid"


def test_direct_ingredient_value_filter_hop_and_exclusion():
    p = enriched_pipeline()
    q1 = "thuốc chứa paracetamol"
    plan1 = p.plan(q1, p.spotter.spot(q1, None))
    assert plan1.relation_name == "HAS_INGREDIENT"
    assert sorted(plan1.hops) == ["efferalgan", "panadol"]

    q2 = "thuốc chứa acetaminophen trừ Efferalgan 500mg"
    plan2 = p.plan(q2, p.spotter.spot(q2, None))
    assert plan2.relation_name == "HAS_INGREDIENT"
    assert plan2.anchors == ["efferalgan"]
    assert plan2.hops == ["panadol"]


def test_origin_resolution_by_trade_head_and_default_origin_exclusion():
    p = enriched_pipeline()
    # "Famotidin" resolves to "famo" and excludes "famo" even without "khác".
    q = "thuốc chữa cùng bệnh với Famotidin"
    planned = p.plan(q, p.spotter.spot(q, None))
    assert planned.relation_name == "TREATS"
    assert planned.anchors == ["famo"]
    assert planned.hops == ["nexium"]


def test_direct_fits_model_hop_narrows_part_type_and_supports_exclusion():
    p = enriched_pipeline()
    q1 = "phụ tùng dành cho xe Honda Air Blade"
    plan1 = p.plan(q1, p.spotter.spot(q1, None))
    assert plan1.relation_name == "FITS"
    assert set(plan1.hops) == {"noi_ab", "piston_ab"}

    q2 = "piston cho xe Honda Air Blade"
    plan2 = p.plan(q2, p.spotter.spot(q2, None))
    assert plan2.relation_name == "FITS"
    assert plan2.hops == ["piston_ab"]

    q3 = "phụ tùng cho xe Honda Air Blade trừ piston"
    plan3 = p.plan(q3, p.spotter.spot(q3, None))
    assert plan3.relation_name == "FITS"
    assert plan3.anchors == ["piston_ab"]
    assert plan3.hops == ["noi_ab"]


def test_is_a_drug_substitution_and_fine_product_type_hop():
    p = enriched_pipeline()
    # Drug substitution prefers HAS_INGREDIENT, then TREATS, over coarse drug.oral.
    q_pan = "thuốc thay thế cho Panadol"
    sub_ing = p.plan(q_pan, p.spotter.spot(q_pan, None))
    assert sub_ing.relation_name == "HAS_INGREDIENT"
    assert sub_ing.anchors == ["panadol"]
    assert sub_ing.hops == ["efferalgan"]

    q_nex = "thuốc thay thế cho Nexium"
    sub_treats = p.plan(q_nex, p.spotter.spot(q_nex, None))
    assert sub_treats.relation_name == "TREATS"
    assert sub_treats.anchors == ["nexium"]
    assert sub_treats.hops == ["famo"]


def test_place_hop_with_exclusion_and_multi_segment_hops():
    _, excluded = _place_plan("đặc sản Bến Tre khác ngoài Kẹo gừng Thành Long")
    assert excluded.relation_name == "ORIGIN"
    assert excluded.anchors == ["keo"]
    assert excluded.hops == ["dua"]

    _, multi = _place_plan("đặc sản Bến Tre và gốm Bát Tràng")
    assert multi.relation_name == "ORIGIN"
    assert multi.value_ids == ["place:ben-tre", "place:bat-trang"]
    assert multi.intents == 2
    assert set(multi.hops) == {"keo", "dua", "bat_trang"}


def _plan(p: SearchPipeline, query: str):
    return p.plan(query, p.spotter.spot(query, None))


def test_fits_never_answers_with_another_kind_of_part():
    p = enriched_pipeline()
    # The model has a piston and a clutch, no spark plug and no wiper.
    for query in (
        "bugi cho xe Air Blade",
        "gạt mưa cho xe Air Blade",
        "bugi lắp được cho xe Air Blade",
    ):
        plan = _plan(p, query)
        assert plan.relation_name != "FITS" and plan.hops == [], query
    # A named maker must not bring its other parts back through the brand path.
    for query in ("bugi cho xe Honda Air Blade", "bugi lắp được cho xe Honda Air Blade"):
        plan = _plan(p, query)
        assert plan.relation_name != "FITS" and plan.hops == [], query


def test_fits_matches_the_part_phrase_whatever_else_surrounds_it():
    p = enriched_pipeline()
    for query in ("Honda piston cho xe Air Blade", "piston chính hãng cho xe Air Blade"):
        plan = _plan(p, query)
        assert plan.relation_name == "FITS" and plan.hops == ["piston_ab"], query


def test_fits_keeps_every_part_when_the_extra_words_name_no_part():
    plan = _plan(enriched_pipeline(), "phụ tùng chính hãng cho xe Honda Air Blade")
    assert plan.relation_name == "FITS"
    assert set(plan.hops) == {"noi_ab", "piston_ab"}


def test_holding_something_is_not_an_ingredient_request():
    p = enriched_pipeline()
    for query in (
        "tủ chứa paracetamol",
        "hộp chứa paracetamol",
        "bình sữa chứa paracetamol",
        "máy lọc có lõi chứa paracetamol",
    ):
        assert _plan(p, query).relation_name != "HAS_INGREDIENT", query


def test_goods_with_an_ingredient_still_reach_the_ingredient_hop():
    p = enriched_pipeline()
    for query in (
        "chứa paracetamol",
        "thuốc chứa paracetamol",
        "tìm thuốc chứa paracetamol",
        "hộp thuốc chứa paracetamol",
        "sản phẩm có chứa paracetamol",
        "thuoc co chua paracetamol",
    ):
        plan = _plan(p, query)
        assert plan.relation_name == "HAS_INGREDIENT", query
        assert sorted(plan.hops) == ["efferalgan", "panadol"], query


def test_a_negated_ingredient_never_returns_the_drugs_that_carry_it():
    p = enriched_pipeline()
    for query in (
        "thuốc không chứa paracetamol",
        "thuốc giảm đau không chứa paracetamol",
        "thuốc không có thành phần paracetamol",
        "thuoc khong co chua paracetamol",
    ):
        plan = _plan(p, query)
        assert plan.relation_name != "HAS_INGREDIENT" and plan.hops == [], query


def test_excluding_every_target_returns_none_of_them():
    _, plan = _place_plan("đặc sản Bến Tre trừ Kẹo gừng Thành Long và Dừa sấy giòn")
    assert plan.relation_name == "ORIGIN" and plan.no_target
    assert plan.hops == [] and set(plan.anchors) == {"keo", "dua"}

    fits = _plan(
        enriched_pipeline(), "piston cho xe Honda Air Blade trừ Piston Honda Air Blade 125"
    )
    assert fits.relation_name == "FITS" and fits.no_target
    assert fits.hops == [] and "piston_ab" in fits.anchors


def test_every_item_of_an_exclusion_list_is_excluded():
    # "kẹo gừng" is not spotted and stands right before a spotted name: it must not be lost.
    _, plan = _place_plan("đặc sản Bến Tre trừ kẹo gừng, Dừa sấy giòn")
    assert set(plan.anchors) == {"keo", "dua"} and plan.hops == []


def test_an_exclusion_that_matches_nothing_is_reported_and_drops_nothing():
    p = enriched_pipeline()
    plan = _plan(p, "phụ tùng cho xe Honda Air Blade trừ gương")
    assert set(plan.hops) == {"noi_ab", "piston_ab"} and plan.anchors == []
    assert plan.unapplied_exclusions == ["gương"]
    assert p._trace(plan, None)["negation"]["unapplied"] == ["gương"]


def test_one_shared_word_does_not_exclude_every_target():
    # "thuốc tiêm" shares only "thuốc" with the product types of these tablets.
    plan = _plan(enriched_pipeline(), "thuốc chứa paracetamol trừ thuốc tiêm")
    assert sorted(plan.hops) == ["efferalgan", "panadol"] and not plan.no_target


def test_an_ingredient_inside_an_excluded_name_excludes_nothing_else():
    p = enriched_pipeline()
    # "famotidin" alone names the ingredient: it excludes the product that carries it.
    plan = _plan(p, "thuốc chữa cùng bệnh với Nexium trừ Famotidin")
    assert "famo" in plan.anchors
    # "dừa" is only a word of this item, which already matches a product by name.
    _, place = _place_plan("đặc sản Bến Tre trừ dừa sấy")
    assert place.anchors == ["dua"] and place.hops == ["keo"]


def test_selling_words_are_not_a_kind_of_part(monkeypatch):
    p = enriched_pipeline()
    # In the full catalogue one of these words alone is part of some product type.
    monkeypatch.setattr(p, "_catalogue_categories", lambda request, accented: {"moto.parts"})
    for query in (
        "phụ tùng chính hãng cho xe Air Blade",
        "phụ tùng giá rẻ chất lượng cho xe Air Blade",
        "phu tung chinh hang cho xe air blade",
    ):
        plan = _plan(p, query)
        assert plan.relation_name == "FITS", query
        assert set(plan.hops) == {"noi_ab", "piston_ab"}, query


def test_excluding_the_only_other_product_returns_none_instead_of_content_search():
    # Both drugs are named, so both are origins; nothing else shares the ingredient.
    plan = _plan(enriched_pipeline(), "thuốc cùng hoạt chất với Panadol trừ Efferalgan 500mg")
    assert plan.relation_name == "HAS_INGREDIENT" and plan.no_target
    assert plan.hops == [] and set(plan.anchors) == {"panadol", "efferalgan"}


def test_an_ingredient_keeps_its_vietnamese_marks_and_marks_decide_a_match():
    from visualseek_retrieval.enrichment import RelationIndex

    graph = {"entities": [{"id": "a", "name": "Bánh flan"}], "edges": []}
    categories = {
        "entities": {"a": {"category": "food.dish", "category_l1": "food"}},
        "ingredients": {"ingredient:trung": "trứng"},
        "edges": [{"src": "a", "rel": "HAS_INGREDIENT", "dst": "ingredient:trung"}],
    }
    index = RelationIndex.build(graph, categories, None)
    assert index.nodes["ingredient:trung"]["label"] == "trứng"
    # "miền Trung" is a region, not eggs.
    assert index.resolve_origins_from_query("món ăn tương tự bánh xèo miền Trung") == []
    assert index.resolve_origins_from_query("món cùng thành phần trứng") == ["a"]
    # Without marks the two spellings cannot be told apart.
    assert index.resolve_origins_from_query("mon cung thanh phan trung") == ["a"]


def _without_pipeline(texts: dict[str, tuple[str, str]] | None = None, drop: str | None = None):
    """The enriched pipeline with the text of its pictures: asset -> (product, text).
    ``drop`` removes one product's ingredient data."""
    categories = {
        **ENRICHED_CATEGORIES,
        "entities": {
            key: {k: v for k, v in info.items() if not (key == drop and k == "ingredients")}
            for key, info in ENRICHED_CATEGORIES["entities"].items()
        },
    }
    texts = {"asset-famo": ("famo", "Hộp thuốc")} if texts is None else texts
    return SearchPipeline(
        ENRICHED_GRAPH,
        DENSE,
        encoder=None,
        client=None,
        categories=categories,
        payloads={a: {"asset_id": a, "entity_ids": [e]} for a, (e, _) in texts.items()},
        asset_texts={a: text for a, (_, text) in texts.items()},
    )


def test_without_an_ingredient_lists_only_drugs_not_recorded_with_it():
    p = _without_pipeline()
    for query in ("thuốc không chứa paracetamol", "thuoc khong co chua paracetamol"):
        plan = _plan(p, query)
        assert set(plan.hops) == {"famo", "nexium"}, query
        assert set(plan.anchors) == {"panadol", "efferalgan"}, query
        # Never presented as a hop to the ingredient: the pages would say the drugs carry it.
        trace = p._trace(plan, None)
        assert not plan.relation and trace["relation"] is None and trace["values"] == []
        assert trace["without"] == {
            "ingredients": ["Paracetamol"],
            "verified": True,
            "unlisted": 0,
        }


def test_without_checks_the_names_and_the_text_of_every_picture():
    # No ingredient edge says so, but a box of Nexium names acetaminophen (= paracetamol).
    p = _without_pipeline({"x": ("nexium", "Chữ trên ảnh: Acetaminophen 500mg")})
    plan = _plan(p, "thuốc không chứa paracetamol")
    assert plan.hops == ["famo"] and "nexium" in plan.anchors


def test_without_leaves_out_a_drug_with_no_ingredient_data():
    plan = _plan(_without_pipeline(drop="nexium"), "thuốc không chứa paracetamol")
    assert plan.hops == ["famo"] and plan.without["unlisted"] == 1


def test_without_keeps_to_the_complaint_asked_for():
    plan = _plan(_without_pipeline(), "thuốc đau dạ dày không chứa famotidin")
    assert plan.hops == ["nexium"] and plan.anchors == ["famo"]


def test_without_returns_nothing_when_it_cannot_be_checked():
    p = _without_pipeline()
    for query in (
        "thuốc không chứa penicillin",  # a class: its members are not recorded as such
        "thuốc không chứa đường",  # an excipient: only active ingredients are recorded
        "thuốc không chứa xyzin",
        "thuốc không chứa Panadol",
        "thuốc không chứa paracetamol và xyzin",
        "thuốc trị chứng lạ không chứa paracetamol",
        "thuốc nhỏ mắt không chứa paracetamol",
    ):
        plan = _plan(p, query)
        assert plan.no_target and plan.hops == [], query
        assert plan.without["verified"] is False, query
        assert p._trace(plan, None)["status"] == "no_target", query
    # Without the picture texts nothing can be checked at all.
    blind = _plan(enriched_pipeline(), "thuốc không chứa paracetamol")
    assert blind.no_target and blind.without["verified"] is False


def test_without_only_takes_over_questions_about_medicine_ingredients():
    p = _without_pipeline()
    for query in ("kem dưỡng không chứa paracetamol", "thuốc không có tác dụng phụ"):
        assert _plan(p, query).without is None, query


def test_without_never_shows_a_picture_that_also_shows_a_carrier():
    from types import SimpleNamespace

    p = _without_pipeline()
    plan = _plan(p, "thuốc không chứa paracetamol")
    shared = SimpleNamespace(payload={"entity_ids": ["famo", "panadol"]})
    clean = SimpleNamespace(payload={"entity_ids": ["famo"]})
    assert p._related(plan, [shared, clean]) == [clean]
