"""Tests for runtime-tunable admin search settings."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from visualseek_api.application.search_settings import SearchSettingsStore
from visualseek_api.core.auth import AuthUser
from visualseek_api.core.errors import ApplicationError
from visualseek_retrieval.fusion import TUNED, FusionSettings
from visualseek_retrieval.pipeline import Settings as TextSettings


def _fake_service():
    settings = TextSettings()
    fusion = SimpleNamespace(settings=FusionSettings(**TUNED.__dict__))
    pipeline = SimpleNamespace(
        settings=settings,
        fusion=fusion,
        entities={"e1": {"name": "Bàn xếp Helinox"}},
    )
    seen_top_k: list[int] = []

    def search(query: str, brand_id=None, branch_scores: bool = False):
        seen_top_k.append(pipeline.settings.top_k)
        return {
            "query": query,
            "out_of_scope": False,
            "timings": {"total": 12.3},
            "channels": {"dense": "ready"},
            "results": [
                {
                    "asset_id": "a" * 64,
                    "score": 0.91,
                    "scores": {"dense": 0.88, "sparse": 1.2, "graph": 0.5},
                    "entity_ids": ["e1"],
                    "categories": ["camping"],
                }
            ],
        }

    executor = ThreadPoolExecutor(max_workers=1)
    service = SimpleNamespace(
        pipeline=pipeline,
        info={"settings": dict(settings.__dict__)},
        image_settings=None,
        composed_settings=None,
        similar_copy=0.97,
        executor=executor,
        search=search,
        seen_top_k=seen_top_k,
    )
    return service


def test_update_apply_persist_and_reset(tmp_path):
    store = SearchSettingsStore(tmp_path, threading.RLock())
    service = _fake_service()
    user = AuthUser(id="u1", email="admin@example.com", role="admin")
    try:
        initial = store.apply_saved(service)
        assert initial["overrides"] == {}
        assert service.pipeline.settings.top_k == 10
        assert service.similar_copy == 0.97

        updated = store.update(
            service,
            {
                "text": {"top_k": 15, "out_of_scope_max": 0.55, "visual_fusion": False},
                "fusion": {"alpha_plain": 0.35},
                "image": {"weak_match": 0.8, "similar_copy": 0.95},
                "composed": {"text_weight": 1.4},
            },
            user,
            note="Tăng độ chặt",
        )
        assert updated["current"]["text"]["top_k"] == 15
        assert updated["overrides"]["text"]["top_k"] == 15
        assert service.pipeline.settings.top_k == 15
        assert service.pipeline.settings.out_of_scope_max == 0.55
        assert service.pipeline.settings.visual_fusion is False
        assert service.pipeline.fusion.settings.alpha_plain == 0.35
        assert service.image_settings.weak_match == 0.8
        assert service.similar_copy == 0.95
        assert service.composed_settings.text_weight == 1.4
        assert len(updated["history"]) == 1
        assert updated["history"][0]["note"] == "Tăng độ chặt"

        # Persisted file survives fresh store + service reload
        reloaded_service = _fake_service()
        try:
            SearchSettingsStore(tmp_path, threading.RLock()).apply_saved(reloaded_service)
            assert reloaded_service.pipeline.settings.top_k == 15
            assert reloaded_service.similar_copy == 0.95
        finally:
            reloaded_service.executor.shutdown(wait=True)

        # Reset single group
        after_reset = store.reset(service, "text", user)
        assert "text" not in after_reset["overrides"]
        assert "image" in after_reset["overrides"]
        assert service.pipeline.settings.top_k == 10
        assert service.similar_copy == 0.95

        # Reset all
        after_all = store.reset(service, None, user)
        assert after_all["overrides"] == {}
        assert service.similar_copy == 0.97
    finally:
        service.executor.shutdown(wait=True)


def test_preview_uses_draft_and_restores_live(tmp_path):
    store = SearchSettingsStore(tmp_path, threading.RLock())
    service = _fake_service()
    try:
        store.apply_saved(service)
        assert service.pipeline.settings.top_k == 10

        preview = store.preview_text(service, "bàn xếp", {"text": {"top_k": 25}})
        assert service.seen_top_k == [25]
        assert service.pipeline.settings.top_k == 10
        assert preview["total"] == 1
        assert preview["results"][0]["product_names"] == ["Bàn xếp Helinox"]
    finally:
        service.executor.shutdown(wait=True)


def test_validation_rejects_out_of_range_and_wrong_types(tmp_path):
    store = SearchSettingsStore(tmp_path, threading.RLock())
    service = _fake_service()
    user = AuthUser(id="u1", email="admin@example.com", role="admin")
    try:
        with pytest.raises(ApplicationError):
            store.update(service, {"text": {"top_k": 999}}, user)
        with pytest.raises(ApplicationError):
            store.update(service, {"text": {"visual_fusion": "yes"}}, user)
        with pytest.raises(ApplicationError):
            store.update(service, {"unknown": {"top_k": 10}}, user)
    finally:
        service.executor.shutdown(wait=True)
