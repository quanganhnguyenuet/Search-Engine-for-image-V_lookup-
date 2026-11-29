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
from visualseek_retrieval.entity_review import EntityReview
from visualseek_retrieval.fusion import VisualFusion

Image = pytest.importorskip("PIL.Image")
A1, A2, B1, HIDDEN = "a1" * 32, "a2" * 32, "b1" * 32, "cc" * 32


def unit(*values: float) -> np.ndarray:
    v = np.array(values, dtype=np.float32)
    return v / np.linalg.norm(v)


class FakeEncoder:
    """Every image encodes to the query vector (1, 0)."""

    def __init__(self) -> None:
        self.calls = 0

    def encode_images(self, images: list) -> np.ndarray:
        self.calls += 1
        assert all(image.mode == "RGB" for image in images)
        return np.stack([unit(1.0, 0.0) for _ in images])


def service(image_vectors: bool = True) -> SearchService:
    ids = [A1, A2, B1, HIDDEN]
    img = np.stack([unit(1, 0.1), unit(1, 0.3), unit(1, 0.9), unit(1, 0.0)])
    payloads = {
        a: {"asset_id": a, "entity_ids": [e], "domain": "shop.vn", "image_path": f"{a}.jpg"}
        for a, e in zip(ids, ["e1", "e1", "e2", "e1"], strict=True)
    }
    pipeline = SimpleNamespace(
        graph={"entities": [{"id": "e1", "name": "Siro ho"}, {"id": "e2", "name": "Nước dừa"}]},
        review=EntityReview(blocked_assets=[HIDDEN]),
        payloads=payloads,
        fusion=VisualFusion(ids, np.zeros((4, 2), np.float32), img) if image_vectors else None,
        image_encoder=FakeEncoder(),
    )
    return SearchService(
        pipeline=pipeline,
        image_paths={},
        image_root=Path("."),
        info={},
        graph_view=None,
        details={A1: {"description": "Siro ho 100 ml", "page_url": "https://shop.vn/a1"}},
    )


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(app.state, "search", service(), raising=False)
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, require_login=False, search_image_max_bytes=200_000
    )
    yield TestClient(app)
    app.dependency_overrides.clear()


def jpeg(size=(320, 240)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, "teal").save(buffer, "JPEG")
    return buffer.getvalue()


def test_upload_returns_images_and_products(client: TestClient) -> None:
    response = client.post("/api/v1/search/image", files={"file": ("q.jpg", jpeg(), "image/jpeg")})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mode"] == "image" and body["source"] == "upload"
    # the blocked image is the closest one, and it is never returned
    assert [hit["asset_id"] for hit in body["results"]] == [A1, A2, B1]
    first = body["results"][0]
    assert first["entity_names"] == ["Siro ho"]
    assert first["image_url"] == f"/api/v1/images/{A1}"
    assert first["description"] == "Siro ho 100 ml"
    assert first["scores"]["img"] == pytest.approx(float(unit(1, 0.1)[0]), abs=1e-3)
    assert [p["entity_id"] for p in body["products"]] == ["e1", "e2"]
    assert body["products"][0]["name"] == "Siro ho" and body["products"][0]["images"] == 2
    assert {"decode", "embed_image", "rank", "total"} <= set(body["timings"])


def test_similar_uses_the_stored_vector_and_skips_the_image_itself(client: TestClient) -> None:
    response = client.get(f"/api/v1/search/similar/{A1}")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["source"] == "similar" and body["source_asset_id"] == A1
    assert A1 not in [hit["asset_id"] for hit in body["results"]]
    assert app.state.search.pipeline.image_encoder.calls == 0


@pytest.mark.parametrize("asset_id", [HIDDEN, "ff" * 32])
def test_similar_refuses_unknown_or_blocked_images(client: TestClient, asset_id: str) -> None:
    assert client.get(f"/api/v1/search/similar/{asset_id}").status_code == 404


def test_bad_uploads_are_refused(client: TestClient) -> None:
    junk = client.post("/api/v1/search/image", files={"file": ("q.jpg", b"nope", "image/jpeg")})
    assert junk.status_code == 400 and junk.json()["error"]["code"] == "invalid_image"
    big = client.post(
        "/api/v1/search/image", files={"file": ("q.bmp", b"x" * 200_001, "image/bmp")}
    )
    assert big.status_code == 413


def test_unavailable_without_image_vectors(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(app.state, "search", service(image_vectors=False))
    response = client.post("/api/v1/search/image", files={"file": ("q.jpg", jpeg(), "image/jpeg")})
    assert response.status_code == 503


def test_search_by_image_needs_a_signed_in_user(client: TestClient) -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, supabase_url="https://project.supabase.co"
    )
    response = client.post("/api/v1/search/image", files={"file": ("q.jpg", jpeg(), "image/jpeg")})
    assert response.status_code == 401


def test_service_ranks_all_entities_of_shared_image_without_mutating_state() -> None:
    srv = service()
    srv.pipeline.payloads[A1]["entity_ids"] = ["e1", "e2"]
    res = srv.search_similar(B1)
    assert res is not None
    assert {p["entity_id"] for p in res["products"]} == {"e1", "e2"}


def test_image_cosines_are_given_when_a_result_is_opened(client) -> None:
    asked: list[tuple] = []

    def image_similarity(query: str, asset_ids: list[str]) -> dict:
        asked.append((query, asset_ids))
        return {a: 0.12 for a in asset_ids}

    app.state.search.pipeline.image_similarity = image_similarity
    response = client.post(
        "/api/v1/search/similarity", json={"query": " siro ho ", "asset_ids": [A1, B1]}
    )

    assert response.status_code == 200, response.text
    assert response.json() == {"image": {A1: 0.12, B1: 0.12}}
    assert asked == [("siro ho", [A1, B1])]
    # A page of results, not the whole collection.
    for asset_ids in ([], [A1] * 51):
        body = {"query": "x", "asset_ids": asset_ids}
        assert client.post("/api/v1/search/similarity", json=body).status_code == 422
