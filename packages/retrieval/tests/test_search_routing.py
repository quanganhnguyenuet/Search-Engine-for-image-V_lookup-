"""Which searches are out of scope, and when the image channel is fused into a text search."""

from types import SimpleNamespace

import numpy as np
import pytest

from visualseek_retrieval.entity_review import EntityReview
from visualseek_retrieval.fusion import VisualFusion
from visualseek_retrieval.pipeline import SearchPipeline, Settings

GRAPH = {
    "fingerprint": "test",
    "entities": [
        {"id": "case", "name": "Vali Roncato Box", "brand_id": None, "aliases": []},
        {"id": "desk", "name": "Bàn gỗ sồi", "brand_id": None, "aliases": []},
    ],
    "brands": [],
    "edges": [],
}
for _entity in GRAPH["entities"]:
    _entity["core"] = _entity["name"]
CATEGORIES = {
    "category_names": {"fashion.bags": "Túi xách", "home.furniture": "Nội thất"},
    "entities": {
        "case": {
            "name": "Vali Roncato Box",
            "product_type": "Vali kéo",
            "category": "fashion.bags",
        },
        "desk": {"name": "Bàn gỗ sồi", "product_type": "Bàn gỗ", "category": "home.furniture"},
    },
}
DENSE = np.eye(2, 3, dtype=np.float32)
# Far from both entity cards, so only the name rule can keep the query in scope.
FAR = np.array([0.0, 0.0, 1.0], dtype=np.float32)


def pipeline(**settings) -> SearchPipeline:
    return SearchPipeline(
        GRAPH, DENSE, None, None, settings=Settings(**settings), categories=CATEGORIES
    )


@pytest.mark.parametrize(
    "query",
    ["vali", "Vali kéo", "bàn gỗ", "cho tôi xem ảnh vali", "tim vali keo", "roncato box"],
)
def test_a_goods_word_of_the_catalogue_is_recognised(query: str) -> None:
    assert pipeline().names_goods(query)


@pytest.mark.parametrize(
    "query",
    [
        "thời tiết ngày mai",
        # holds a goods word, but the query as a whole is not one
        "lịch sử chiếc vali",
        "vải",  # another accent is another word
        "cho tôi xem",
        "",
    ],
)
def test_other_queries_are_not(query: str) -> None:
    assert not pipeline().names_goods(query)


@pytest.mark.parametrize(
    ("query", "scope_by_name", "rejected"),
    [
        ("vali", True, False),
        ("vali", False, True),  # the behaviour before the rule
        ("thời tiết ngày mai", True, True),
    ],
)
def test_the_gate_lets_a_goods_word_through(query, scope_by_name, rejected) -> None:
    p = pipeline(scope_by_name=scope_by_name)

    plan = p.plan(query, p.spotter.spot(query, FAR))

    assert plan.out_of_scope is rejected


IMAGES = ["t1", "t2", "x1", "x2"]
KINDS = {"t1": "bags", "t2": "bags", "x1": "drills", "x2": "bags"}
LOOKS = np.array([[0, 1], [0, 1], [1, 0], [0.9, 0.4]], dtype=np.float32)
TEXT_PAGE = [SimpleNamespace(payload={"asset_id": a}) for a in ("t1", "t2")]


def fused_pipeline(agreement: float, categories=CATEGORIES, blocked=()) -> SearchPipeline:
    return SearchPipeline(
        GRAPH,
        DENSE,
        None,
        None,
        settings=Settings(top_k=2, fusion_agreement=agreement),
        review=EntityReview(blocked_assets=list(blocked)),
        categories=categories,
        fusion=VisualFusion(IMAGES, np.zeros((4, 3), np.float32), LOOKS),
        payloads={a: {"asset_id": a, "categories": [KINDS[a]]} for a in IMAGES},
    )


def agrees(**kwargs) -> bool:
    # The picture the words call up is closest to x1 (a drill), then x2 (a bag).
    return fused_pipeline(**kwargs)._image_agrees(TEXT_PAGE, np.array([1.0, 0.0], np.float32))


def test_the_image_channel_is_used_only_when_it_finds_the_same_kind_of_goods() -> None:
    # one of its two best images is a bag like the text results
    assert not agrees(agreement=0.9)
    assert agrees(agreement=0.5)
    # with the drill hidden, both of its best images are bags
    assert agrees(agreement=0.9, blocked=["x1"])


def test_without_the_check_or_without_labels_fusion_stays_on() -> None:
    assert agrees(agreement=0.0)
    assert agrees(agreement=0.9, categories=None)
