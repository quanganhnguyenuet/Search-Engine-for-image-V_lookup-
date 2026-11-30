from collections.abc import Iterator
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from visualseek_api.application.graph_explore import GraphExplorer, UnknownNode
from visualseek_api.application.graph_view import GraphView
from visualseek_api.core.config import Settings, get_settings
from visualseek_api.main import app

NAMES = {"a": "Paracetamol 500", "b": "Ibuprofen 400", "c": "Kẹo dừa Bến Tre", "d": "a (trùng)",
         "e": "Đồ chưa rõ"}  # fmt: skip
GRAPH = {
    "entities": [{"id": e, "name": name} for e, name in NAMES.items()],
    "brands": [{"id": "brand:dhg", "name": "DHG"}, {"id": "brand:none", "name": "Không ai"}],
    "edges": [
        {"src": "a", "rel": "MADE_BY", "dst": "brand:dhg", "reviewed": True},
        {"src": "b", "rel": "MADE_BY", "dst": "brand:dhg"},
    ],
}
CATEGORIES = {
    "category_names": {"drug.oral": "Tân dược", "drug.skin": "Bôi ngoài", "food.sweet": "Kẹo"},
    "purposes": {"purpose:giam-dau": "giảm đau", "purpose:ha-sot": "hạ sốt"},
    "places": {"place:ben-tre": "Bến Tre"},
    "entities": {
        "a": {"category": "drug.oral", "product_type": "Thuốc giảm đau"},
        "b": {"category": "drug.skin"},
        "c": {"category": "food.sweet"},
    },
    "edges": [
        {"src": "a", "rel": "TREATS", "dst": "purpose:ha-sot", "source": "gemini"},
        {"src": "a", "rel": "TREATS", "dst": "purpose:giam-dau", "source": "gemini"},
        {"src": "b", "rel": "TREATS", "dst": "purpose:giam-dau", "source": "gemini"},
        {"src": "c", "rel": "ORIGIN", "dst": "place:ben-tre", "source": "gemini"},
    ],
}
TAXONOMY = {
    "categories": [
        {"id": "drug", "name": "Thuốc", "children": [{"id": "drug.oral"}, {"id": "drug.skin"}]},
        {"id": "food", "name": "Thực phẩm", "children": [{"id": "food.sweet"}]},
    ]
}
# d is a duplicate record of a: the review merges it into a.
REVIEW = SimpleNamespace(canonical=lambda e: "a" if e == "d" else e)


def explorer(images: dict | None = None) -> GraphExplorer:
    return GraphExplorer(GraphView(GRAPH, CATEGORIES, REVIEW), TAXONOMY, images)


def below(node_id: str, **options) -> list[tuple]:
    page = explorer().children(node_id, **options)
    return [(c["id"], c["children"]) for c in page["children"]]


def test_the_root_of_each_view_lists_the_largest_first() -> None:
    assert below("root") == [("group:drug", 2), ("group:food", 1), ("group:none", 1)]
    assert below("root", view="brand") == [("brand:dhg", 2)]  # a brand nothing links to is left out
    assert below("root", view="purpose") == [("purpose:giam-dau", 2), ("purpose:ha-sot", 1)]


def test_a_category_view_goes_down_to_products_and_their_relations() -> None:
    # equally large: by name ("Bôi ngoài" before "Tân dược")
    assert below("group:drug") == [("category:drug.skin", 1), ("category:drug.oral", 1)]
    assert below("group:none") == [("e", 0)]
    products = explorer().children("category:drug.oral")["children"]
    assert [(p["id"], p["rel"], p["detail"]) for p in products] == [("a", "IS_A", "Thuốc giảm đau")]
    # Opened from its category, the product shows its other relations, in a fixed order; each
    # count leaves out the product it hangs below.
    page = explorer().children("a", exclude="category:drug.oral")
    assert [(c["id"], c["rel"], c["children"], c["reviewed"]) for c in page["children"]] == [
        ("brand:dhg", "MADE_BY", 1, True),
        ("purpose:giam-dau", "TREATS", 1, False),
        ("purpose:ha-sot", "TREATS", 0, False),
    ]
    assert products[0]["children"] == 3 == page["total"]
    assert below("brand:dhg", exclude="a") == [("b", 2)]


def test_merged_records_are_one_product() -> None:
    overview = explorer().overview()

    assert (overview["products"], overview["uncategorised"], overview["top_categories"]) == (
        4,
        1,
        2,
    )
    assert overview["values"]["brand"] == 1
    assert overview["relations"] == {
        "MADE_BY": 2,
        "IS_A": 3,
        "TREATS": 3,
        "ORIGIN": 1,
    }


def test_children_come_a_page_at_a_time_and_filter_without_accents() -> None:
    first = explorer().children("root", limit=2)
    second = explorer().children("root", limit=2, offset=first["next"])

    assert (len(first["children"]), first["total"], first["next"]) == (2, 3, 2)
    assert ([c["id"] for c in second["children"]], second["next"]) == (["group:none"], None)
    page = explorer().children("root", view="purpose", query="ha sot")
    assert [c["label"] for c in page["children"]] == ["hạ sốt"]
    assert page["total"] == 1


def test_find_ranks_names_that_start_with_the_words_first() -> None:
    assert [n["id"] for n in explorer().find("ben tre")] == ["place:ben-tre", "c"]
    assert [n["id"] for n in explorer().find("thuoc")] == ["group:drug"]
    assert explorer().find("   ") == []


def test_a_product_has_its_first_image() -> None:
    assert explorer({"a": ["f" * 64]}).node("a")["thumb"] == "f" * 64
    assert explorer().node("a")["thumb"] is None


def test_a_hidden_image_is_not_a_thumbnail() -> None:
    review = SimpleNamespace(canonical=REVIEW.canonical, blocked_assets=[])
    shown = GraphExplorer(GraphView(GRAPH, CATEGORIES, review), TAXONOMY, {"a": ["1", "2"]})
    assert shown.node("a")["thumb"] == "1"

    review.blocked_assets = ["1"]  # hidden in /admin after the explorer was built

    assert shown.node("a")["thumb"] == "2"


@pytest.mark.parametrize("node_id", ["nope", "group:nope", "brand:none-such"])
def test_an_unknown_node_is_named(node_id) -> None:
    with pytest.raises(UnknownNode):
        explorer().children(node_id)


# ---- the routes ------------------------------------------------------------------------------


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    service = SimpleNamespace(graph_view=GraphView(GRAPH, CATEGORIES, REVIEW))
    monkeypatch.setattr(app.state, "search", service, raising=False)
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, require_login=False)
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_the_overview_routes(client: TestClient) -> None:
    root = client.get("/api/v1/graph/explore?view=brand").json()
    assert (root["node"]["kind"], [c["label"] for c in root["children"]]) == ("root", ["DHG"])
    assert client.get("/api/v1/graph/overview").json()["products"] == 4
    found = client.get("/api/v1/graph/find", params={"q": "ibupro"}).json()
    assert [n["id"] for n in found] == ["b"]
    missing = client.get("/api/v1/graph/explore?id=nope")
    assert (missing.status_code, missing.json()["error"]["code"]) == (404, "not_found")
    assert client.get("/api/v1/graph/explore?limit=1000").status_code == 422


def test_the_overview_routes_need_a_signed_in_user(client: TestClient) -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, require_login=True, supabase_url="https://x.supabase.co"
    )

    for url in ("/api/v1/graph/overview", "/api/v1/graph/explore", "/api/v1/graph/find?q=a"):
        assert client.get(url).status_code == 401
