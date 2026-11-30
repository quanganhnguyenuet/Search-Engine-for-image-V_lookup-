from types import SimpleNamespace

import numpy as np
import pytest

from visualseek_retrieval.composed_search import (
    ChannelScores,
    ComposedSettings,
    TextIntent,
    compose,
    rank_composed,
)
from visualseek_retrieval.image_search import ImageSearchSettings, rank_scores

IDS = ["a1", "a2", "b1", "c1"]
OWNERS = {"a1": ["A"], "a2": ["A"], "b1": ["B"], "c1": ["C"]}
# Product A looks most like the picture, then B, then C; the words point the other way.
SCORES = ChannelScores(
    image=np.array([0.90, 0.88, 0.80, 0.60], np.float32),
    clip=np.array([0.01, 0.01, 0.10, 0.12], np.float32),
    doc=np.array([0.30, 0.30, 0.60, 0.65], np.float32),
)
PLAIN = ImageSearchSettings(top_k=4, group_by_product=False)


def rows_showing(wanted: frozenset[str]) -> np.ndarray:
    return np.array([bool(wanted.intersection(OWNERS[a])) for a in IDS])


def rank(intent: TextIntent | None = None, grouping=PLAIN, **settings) -> list[str]:
    ranking = rank_composed(
        SCORES,
        IDS,
        OWNERS.__getitem__,
        rows_showing,
        intent or TextIntent(),
        ComposedSettings(**settings),
        grouping,
    )
    return [asset_id for asset_id, _ in ranking.hits]


def test_without_text_weight_it_is_image_to_image_search() -> None:
    off = ComposedSettings(text_weight=0.0, target_bonus=0.0)
    np.testing.assert_array_equal(compose(SCORES, off), SCORES.image)
    grouping = ImageSearchSettings(top_k=4)
    expected = rank_scores(SCORES.image, IDS, OWNERS.__getitem__, grouping)
    assert rank(grouping=grouping, text_weight=0.0, target_bonus=0.0) == [
        a for a, _ in expected.hits
    ]


def test_the_words_steer_the_order() -> None:
    assert rank(text_weight=0.0) == ["a1", "a2", "b1", "c1"]
    # B and C match the words; B also looks more like the picture, so it takes a heavier
    # weight for C, the best match of the words, to pass it.
    assert rank(text_weight=3.0)[:2] == ["b1", "c1"]
    assert rank(text_weight=20.0)[:2] == ["c1", "b1"]


def test_a_named_product_is_lifted() -> None:
    intent = TextIntent(targets=frozenset({"B"}))

    assert rank(intent, text_weight=0.0, target_bonus=3.0)[0] == "b1"
    assert rank(intent, text_weight=0.0, target_bonus=0.0)[0] == "a1"


def test_an_excluded_product_is_never_shown_even_when_it_is_the_closest() -> None:
    assert rank(TextIntent(excluded=frozenset({"A"})), text_weight=0.0) == ["b1", "c1"]


def test_only_allowed_products_are_shown_and_they_may_rank_far_down() -> None:
    # depth 1: without masking the scores first, the only allowed row would be cut away.
    shallow = ImageSearchSettings(top_k=4, depth=1, group_by_product=False)

    assert rank(TextIntent(allowed=frozenset({"C"})), shallow, text_weight=0.0) == ["c1"]
    assert rank(TextIntent(allowed=frozenset()), shallow) == []


def test_a_picture_that_also_shows_an_excluded_product_is_hidden() -> None:
    owners = {**OWNERS, "b1": ["B", "A"]}
    ranking = rank_composed(
        SCORES,
        IDS,
        owners.__getitem__,
        lambda wanted: np.array([bool(wanted.intersection(owners[a])) for a in IDS]),
        TextIntent(excluded=frozenset({"A"})),
        ComposedSettings(text_weight=0.0),
        PLAIN,
    )

    assert [a for a, _ in ranking.hits] == ["c1"]


def plan(**fields):
    base = dict(
        seeds=[],
        hops=[],
        generic_hits=[],
        anchors=[],
        negation=False,
        without=None,
        dense_seed=False,
    )
    return SimpleNamespace(**{**base, **fields})


@pytest.mark.parametrize(
    ("fields", "targets", "excluded", "allowed"),
    [
        ({"seeds": ["x"], "hops": ["y-old"]}, {"x", "y"}, set(), None),
        # a guess from embedding similarity names nothing
        ({"seeds": ["x"], "dense_seed": True}, set(), set(), None),
        # anchors are only left out when the words exclude them
        ({"hops": ["y"], "anchors": ["z"]}, {"y"}, set(), None),
        ({"hops": ["y"], "anchors": ["z"], "negation": True}, {"y"}, {"z"}, None),
        # "không chứa": only the verified drugs, and none when nothing could be verified
        (
            {"hops": ["y"], "anchors": ["z"], "without": {"verified": True}},
            {"y"},
            {"z"},
            {"y"},
        ),
        ({"without": {"verified": False}}, set(), set(), set()),
    ],
)
def test_intent_from_a_plan(fields, targets, excluded, allowed) -> None:
    intent = TextIntent.from_plan(plan(**fields), lambda e: e.removesuffix("-old"))

    assert intent.targets == targets
    assert intent.excluded == excluded
    assert intent.allowed == (None if allowed is None else frozenset(allowed))
