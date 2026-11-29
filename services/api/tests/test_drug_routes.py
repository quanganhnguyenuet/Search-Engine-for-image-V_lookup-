import io
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from visualseek_api.application.search import SearchService
from visualseek_api.core.config import Settings, get_settings
from visualseek_api.main import app

ASSET = "a1" * 32
LABELS = {
    "med": {"category": "drug.oral", "form_factor": "viên nén", "source": "gemini"},
    "sup": {"category": "drug.supplement", "form_factor": "siro", "source": "human"},
}


class FakePipeline:
    """Answers with the one product of the asked scope and records that scope."""

    def __init__(self) -> None:
        self.entities = {"med": {"name": "Famotidin"}, "sup": {"name": "Folimax"}}
        self.payloads = {ASSET: {"domain": "shop.vn"}}
        self.review = SimpleNamespace(canonical=lambda e: e)
        self.enrichment = SimpleNamespace(
            values_of=lambda rel, ids: ["p"] if rel == "TREATS" else [],
            edges={("TREATS", e, "p"): {"source": "gemini", "reviewed": False} for e in LABELS},
            nodes={"p": {"label": "dạ dày"}},
        )
        self.scopes: list[frozenset[str]] = []
        # For search by photo: the supplement's picture is the closer one.
        self.review.blocked_assets = []
        self.payloads["b2" * 32] = {"entity_ids": ["sup"]}
        self.payloads[ASSET]["entity_ids"] = ["med"]
        self.review.result_ids = lambda asset_id, ids: list(ids)
        self.fusion = SimpleNamespace(
            asset_ids=[ASSET, "b2" * 32],
            img=np.array([[0.8, 0.6], [1.0, 0.0]], dtype=np.float32),
        )
        self.image_encoder = SimpleNamespace(
            encode_images=lambda images: np.array([[1.0, 0.0]] * len(images), dtype=np.float32)
        )

    def search(self, query, scope):
        self.scopes.append(scope)
        return {
            "query": query,
            "results": [{"asset_id": ASSET, "entity_ids": sorted(scope), "score": 1.0}],
            "trace": {
                "relation": "TREATS",
                "values": [{"id": "p", "label": "dạ dày"}],
                "status": "expanded",
            },
            "plan": {"seeds": [], "dense_seed": False},
            "outside_scope": [],
            "out_of_scope": False,
            "clarification": None,
            "timings": {"total": 1.0},
        }


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    service = SearchService(
        pipeline=FakePipeline(),
        image_paths={},
        image_root=Path("."),
        info={},
        graph_view=None,
        details={ASSET: {"description": "hộp", "page_url": "https://shop.vn/a"}},
        categories={"entities": LABELS},
    )
    monkeypatch.setattr(app.state, "search", service, raising=False)
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, require_login=False)
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.mark.parametrize(("section", "expected"), [("medicine", "med"), ("supplement", "sup")])
def test_each_section_searches_only_its_own_products(client, section, expected) -> None:
    response = client.post(
        "/api/v1/drugs/search", json={"query": "thuốc dạ dày", "section": section}
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert app.state.search.pipeline.scopes == [frozenset({expected})]
    [card] = body["drugs"]
    assert card["entity_id"] == expected and card["reason"] == "purpose"
    assert body["fuzzy_name"] is False
    assert card["purposes"][0]["reviewed"] is False and card["purposes"][0]["matched"] is True
    assert card["images"][0] == {
        "asset_id": ASSET,
        "image_url": f"/api/v1/images/{ASSET}",
        "domain": "shop.vn",
        "description": "hộp",
        "page_url": "https://shop.vn/a",
    }


def test_medicine_is_the_default_section(client) -> None:
    client.post("/api/v1/drugs/search", json={"query": "Famotidin"})

    assert app.state.search.pipeline.scopes == [frozenset({"med"})]


def test_an_unknown_section_is_refused(client) -> None:
    response = client.post("/api/v1/drugs/search", json={"query": "x", "section": "all"})

    assert response.status_code == 422


def photo() -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (64, 64), (200, 30, 30)).save(buffer, "PNG")
    return buffer.getvalue()


def test_a_photo_search_stays_in_its_section_and_points_to_a_closer_one(client) -> None:
    response = client.post(
        "/api/v1/drugs/search/image",
        files={"file": ("box.png", photo(), "image/png")},
        data={"section": "medicine"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    [card] = body["drugs"]
    assert (card["entity_id"], card["reason"]) == ("med", "image")
    assert card["images"][0]["asset_id"] == ASSET
    assert body["other_section"] == {"section": "supplement", "name": "Folimax", "best_cosine": 1.0}


def test_a_photo_search_in_the_closest_section_mentions_no_other(client) -> None:
    response = client.post(
        "/api/v1/drugs/search/image",
        files={"file": ("box.png", photo(), "image/png")},
        data={"section": "supplement"},
    )

    body = response.json()
    assert [c["entity_id"] for c in body["drugs"]] == ["sup"]
    assert body["other_section"] is None


def test_a_photo_search_takes_the_form_filter(client) -> None:
    response = client.post(
        "/api/v1/drugs/search/image",
        files={"file": ("box.png", photo(), "image/png")},
        data={"section": "medicine", "forms": ["injection"]},
    )

    assert response.status_code == 200, response.text
    assert response.json()["drugs"] == []


def test_drug_routes_need_a_signed_in_user(client) -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, supabase_url="https://project.supabase.co"
    )
    assert client.post("/api/v1/drugs/search", json={"query": "x"}).status_code == 401
    assert client.get("/api/v1/drugs/facets").status_code == 401
    upload = {"file": ("box.png", b"x", "image/png")}
    assert client.post("/api/v1/drugs/search/image", files=upload).status_code == 401


def test_a_search_says_which_people_the_query_asks_for(client) -> None:
    def audience(query: str) -> list[str]:
        response = client.post("/api/v1/drugs/search", json={"query": query})
        return response.json()["audience"]

    assert audience("thuốc hạ sốt cho trẻ em") == ["children"]
    assert audience("thuốc dị ứng cho bà bầu") == ["pregnancy"]
    assert audience("thuốc đau dạ dày") == []


def test_a_card_is_flagged_for_the_people_the_query_names(client) -> None:
    service = app.state.search
    # The pictured box lists codeine, which no label of the product records.
    service.asset_entities[ASSET] = ["med"]
    service.details[ASSET]["description"] = "Sản phẩm: x Trang: y Chữ trên ảnh: Codein 10mg"

    def cards(query: str) -> list[dict]:
        response = client.post("/api/v1/drugs/search", json={"query": query})
        return response.json()["drugs"]

    [flag] = cards("thuốc ho cho trẻ em")[0]["cautions"]
    assert (flag["rule"], flag["audience"]) == ("codeine", "children")
    assert flag["reason"] and flag["sources"][0]["url"].startswith("https://www.nhs.uk/")
    # A query that names nobody flags nothing.
    assert cards("thuốc ho")[0]["cautions"] == []
    # A rejected or hidden picture is not evidence about the product.
    service.pipeline.review.blocked_assets = [ASSET]
    assert cards("thuốc ho cho trẻ em")[0]["cautions"] == []
