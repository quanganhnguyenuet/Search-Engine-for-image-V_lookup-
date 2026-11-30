"""Text + image to image search: the picture says which object, the words steer the ranking.

Three scores per corpus image, all from matrices already in memory (no vector-store call):

  image  SigLIP2: query picture vs corpus picture
  clip   SigLIP2: query words vs corpus picture (the text tower of the same space)
  doc    bge-m3: query words vs the description that was embedded for the corpus picture

plus what the words name in the catalogue, read by the same S1/S2 steps as text search: images
of the named products (or of a named brand) get a bonus, excluded products are never shown, and
"thuốc không chứa X" keeps its rule of showing verified products only.

The result stays on the scale of the image cosine:

  score = image + std(image) * (text_weight * text + target_bonus * named)
  text  = clip_share * z(clip) + (1 - clip_share) * z(doc)

z is taken over the whole corpus. With text_weight = target_bonus = 0 this is exactly image to
image search, so the grouping by product tuned for it (``image_search.rank_scores``) still
applies. The weights are chosen on the dev split of scripts/benchmark_modes.py.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

import numpy as np

from visualseek_retrieval.fusion import zscore
from visualseek_retrieval.image_search import ImageRanking, ImageSearchSettings, rank_scores


@dataclass(frozen=True)
class ComposedSettings:
    """Chosen on the dev products (scripts/benchmark_modes.py tune, 400 queries, 2026-11-30):
    nDCG@10 0.782 by the picture alone, 0.878 with these; nearby weights score within 0.005.
    bge-m3 alone reached 0.872 and SigLIP2 text alone 0.837."""

    # Weight of the words against the picture, in standard deviations of the image cosine.
    text_weight: float = 1.0
    # Share of the SigLIP2 words-to-picture score in the text signal; the rest is bge-m3.
    clip_share: float = 0.25
    # Extra for images of the products the words name, in the same unit.
    target_bonus: float = 1.0


@dataclass(frozen=True)
class TextIntent:
    """What the words name, as canonical product ids."""

    # Named products, a named brand's products or the targets of a relation in the words.
    targets: frozenset[str] = frozenset()
    # Never shown: "trừ X", or drugs that carry the substance asked to be absent.
    excluded: frozenset[str] = frozenset()
    # Not None: only these may be shown ("không chứa X": the verified drugs, maybe none).
    allowed: frozenset[str] | None = None

    @classmethod
    def from_plan(cls, plan, canonical: Callable[[str], str]) -> TextIntent:
        """From ``SearchPipeline.plan``. The out-of-scope, clarification and no-target gates
        of text search do not apply: here the picture says what is searched."""

        def ids(*groups: Iterable[str]) -> frozenset[str]:
            return frozenset(canonical(e) for group in groups for e in group)

        excluded = ids(plan.anchors) if plan.negation or plan.without is not None else ids()
        # A dense seed is a guess from embedding similarity, not a name found in the words.
        named = ids() if plan.dense_seed else ids(plan.seeds, plan.hops, plan.generic_hits)
        allowed = ids(plan.hops) if plan.without is not None else None
        return cls(targets=named - excluded, excluded=excluded, allowed=allowed)


@dataclass
class ChannelScores:
    """One value per corpus row (the row order of ``VisualFusion``)."""

    image: np.ndarray
    clip: np.ndarray
    doc: np.ndarray


def channel_scores(
    fusion, image_vector: np.ndarray, clip_vector: np.ndarray, doc_vector: np.ndarray
) -> ChannelScores:
    return ChannelScores(
        image=fusion.img @ image_vector.astype(fusion.img.dtype, copy=False),
        clip=fusion.img @ clip_vector.astype(fusion.img.dtype, copy=False),
        doc=fusion.doc @ doc_vector.astype(fusion.doc.dtype, copy=False),
    )


def compose(
    scores: ChannelScores, settings: ComposedSettings, named: np.ndarray | None = None
) -> np.ndarray:
    """One score per row; ``named`` marks the rows that show a product the words name."""
    share = settings.clip_share
    text = share * zscore(scores.clip) + (1.0 - share) * zscore(scores.doc)
    steer = settings.text_weight * text
    if named is not None:
        steer = steer + settings.target_bonus * named.astype(np.float32)
    return scores.image + float(scores.image.std()) * steer


def rank_composed(
    scores: ChannelScores,
    asset_ids: list[str],
    entities_of: Callable[[str], list[str]],
    rows_showing: Callable[[frozenset[str]], np.ndarray],
    intent: TextIntent,
    settings: ComposedSettings | None = None,
    grouping: ImageSearchSettings | None = None,
    exclude: Iterable[str] = (),
) -> ImageRanking:
    """``entities_of``: the products an image may be shown for (empty: never shown).
    ``rows_showing``: boolean mask of the rows that show any of the given products."""
    s = settings or ComposedSettings()
    named = rows_showing(intent.targets) if intent.targets and s.target_bonus else None
    fused = compose(scores, s, named)
    product_of = entities_of
    if intent.excluded or intent.allowed is not None:
        # Out of the ranking before the cut: rows dropped after it would leave the page
        # empty when the excluded products are the closest, or the allowed ones far down.
        keep = np.ones(len(fused), dtype=bool)
        if intent.allowed is not None:
            keep &= rows_showing(intent.allowed)
        if intent.excluded:
            keep &= ~rows_showing(intent.excluded)
        fused = np.where(keep, fused, -np.inf)

        def product_of(asset_id: str) -> list[str]:
            owners = entities_of(asset_id)
            # A picture that also shows an excluded product is not shown at all.
            if intent.excluded.intersection(owners):
                return []
            if intent.allowed is not None:
                return [e for e in owners if e in intent.allowed]
            return owners

    return rank_scores(fused, asset_ids, product_of, grouping, exclude=exclude)
