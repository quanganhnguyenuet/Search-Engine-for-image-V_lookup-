"""Image to image search on the in-memory SigLIP2 image matrix (``VisualFusion.img``).

The query image goes through the same SigLIP2 image tower and preprocessing as the corpus
(``ImageTextEncoder.encode_images``, ``scripts/embed_images.py``), so query and corpus vectors
live in one space. Ranking is one matrix product over every image held in memory, uploads
included: no vector-store round trip.

Images are then grouped by product (canonical entity). When the best product clearly beats
the second one, its images fill the page; otherwise the page is shared between the closest
products. Chosen on a leave-one-out split of the corpus (scripts/evaluate_image_search.py):
image Recall@10 0.72 -> 0.83 against plain cosine order, for a small loss in how often the
right product appears at all in the top 10 (0.96 -> 0.92), which the separate product list
makes up for.
"""

from __future__ import annotations

import io
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

import numpy as np


@dataclass(frozen=True)
class ImageSearchSettings:
    top_k: int = 10
    # Images looked at before grouping; enough for 10 products of 20 images each.
    depth: int = 200
    # A product's score is its best cosine plus half the mean of its best ``group_images``.
    group_images: int = 3
    # Product-score lead over the runner-up above which the best product fills the page.
    confident_margin: float = 0.01
    lead_slots: int = 5
    other_slots: int = 3
    # False: plain cosine order (the baseline of the evaluation).
    group_by_product: bool = True
    products: int = 5
    # Below this best cosine nothing in the collection looks much like the query. A soft hint,
    # not a gate: it flags 1.7 % of in-collection queries whose first image is right (0.80: 8 %)
    # but only 35 % of photos of products the collection lacks (their median best cosine is
    # 0.79: same-category look-alikes), so cosine alone cannot tell "not in the collection".
    weak_match: float = 0.75


@dataclass
class ProductMatch:
    entity_id: str
    score: float
    best_cosine: float
    images: int
    asset_id: str


@dataclass
class ImageRanking:
    # (asset_id, cosine) in display order
    hits: list[tuple[str, float]]
    products: list[ProductMatch]
    margin: float | None
    confident: bool
    best_cosine: float | None
    weak: bool
    examined: int = 0
    timings: dict[str, float] = field(default_factory=dict)


def product_score(cosines: list[float], group_images: int) -> float:
    """Best cosine plus half the mean of the best few: one lucky look-alike counts for less
    than several close views of the same product."""
    best = cosines[:group_images]
    return cosines[0] + 0.5 * float(np.mean(best))


def _owners(raw: str | Iterable[str] | None) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        return [raw] if raw else []
    return list(dict.fromkeys(item for item in raw if item))


def rank_images(
    img: np.ndarray,
    asset_ids: list[str],
    query: np.ndarray,
    product_of: Callable[[str], str | Iterable[str] | None],
    settings: ImageSearchSettings | None = None,
    exclude: Iterable[str] = (),
    hide_above: float | None = None,
) -> ImageRanking:
    """Rank the rows of ``img`` (L2-normalised, row i = ``asset_ids[i]``) against ``query``.

    ``product_of`` returns the product (or products) an image belongs to, or None/empty for an
    image that must not be shown (blocked, hidden, deleted upload, no product). ``hide_above``
    drops images at least that close to the query: copies of the query picture re-hosted on
    other pages.
    """
    scores = img @ query.astype(img.dtype, copy=False)
    return rank_scores(scores, asset_ids, product_of, settings, exclude, hide_above)


def rank_scores(
    scores: np.ndarray,
    asset_ids: list[str],
    product_of: Callable[[str], str | Iterable[str] | None],
    settings: ImageSearchSettings | None = None,
    exclude: Iterable[str] = (),
    hide_above: float | None = None,
) -> ImageRanking:
    """``rank_images`` from one score per row, already computed: the cosines of the query
    picture, or those cosines steered by words (``composed_search``). Every "cosine" of the
    ranking is then that score."""
    s = settings or ImageSearchSettings()
    skip = set(exclude)
    hidden = int((scores >= hide_above).sum()) if hide_above is not None else 0
    # Over-fetch: blocked, excluded or hidden rows are dropped after the cut.
    k = min(len(scores), s.depth + len(skip) + hidden + 64)
    if k == 0:
        return ImageRanking([], [], None, False, None, True)
    top = np.argpartition(-scores, k - 1)[:k]
    top = top[np.argsort(-scores[top], kind="stable")]

    groups: dict[str, list[tuple[str, float]]] = {}
    flat: list[tuple[str, float]] = []
    taken = 0
    for row in top:
        asset_id = asset_ids[row]
        if asset_id in skip or (hide_above is not None and scores[row] >= hide_above):
            continue
        owners = _owners(product_of(asset_id))
        if not owners:
            continue
        entry = (asset_id, float(scores[row]))
        flat.append(entry)
        for product in owners:
            groups.setdefault(product, []).append(entry)
        taken += 1
        if taken >= s.depth:
            break
    if not groups:
        return ImageRanking([], [], None, False, None, True, examined=taken)

    scored = {
        product: product_score([c for _, c in images], s.group_images)
        for product, images in groups.items()
    }
    order = sorted(
        groups, key=lambda p: (-round(scored[p], 6), -round(groups[p][0][1], 6), p)
    )
    margin = scored[order[0]] - scored[order[1]] if len(order) > 1 else None
    confident = margin is None or margin >= s.confident_margin

    quota = {p: s.other_slots for p in order}
    quota[order[0]] = s.top_k if confident else s.lead_slots
    hits: list[tuple[str, float]] = []
    used: set[str] = set()
    for p in order:
        picked = 0
        for image in groups[p]:
            if picked >= quota[p]:
                break
            if image[0] not in used:
                used.add(image[0])
                hits.append(image)
                picked += 1
        if len(hits) >= s.top_k:
            hits = hits[: s.top_k]
            break
    if len(hits) < s.top_k:  # few products: fill with their remaining images, best first
        for p in order:
            for image in groups[p]:
                if image[0] not in used:  # one image can belong to several products
                    used.add(image[0])
                    hits.append(image)
        hits = hits[: s.top_k]
    if not s.group_by_product:
        hits = flat[: s.top_k]

    products = [
        ProductMatch(
            entity_id=product,
            score=round(scored[product], 4),
            best_cosine=round(groups[product][0][1], 4),
            images=len(groups[product]),
            asset_id=groups[product][0][0],
        )
        for product in order[: s.products]
    ]
    best = groups[order[0]][0][1]
    return ImageRanking(
        hits=[(a, round(c, 4)) for a, c in hits],
        products=products,
        margin=round(margin, 4) if margin is not None else None,
        confident=confident,
        best_cosine=round(best, 4),
        weak=best < s.weak_match,
        examined=taken,
    )


class InvalidImage(ValueError):
    pass


# The SigLIP2 processor resizes to 224 x 224; decoding a JPEG at no less than twice that keeps
# the result the same while skipping most of the work on a phone photo.
DECODE_MIN_SIDE = 448
MIN_SIDE = 32


def read_query_image(data: bytes):
    """A PIL image ready for ``ImageTextEncoder.encode_images``, or InvalidImage."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        image = Image.open(io.BytesIO(data))
        if image.format == "JPEG":
            image.draft("RGB", (DECODE_MIN_SIDE, DECODE_MIN_SIDE))
        image.seek(0)  # first frame of an animated GIF or WebP, like the corpus
        image.load()
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as error:
        raise InvalidImage("The file is not a readable image.") from error
    if image.format not in {"JPEG", "PNG", "WEBP", "GIF", "BMP"}:
        raise InvalidImage("Use a JPEG, PNG, WebP or GIF image.")
    if min(image.size) < MIN_SIDE:
        raise InvalidImage("The image is too small.")
    # A phone photo carries its rotation in EXIF; the corpus images are web images without it.
    image = ImageOps.exif_transpose(image)
    return image.convert("RGB")
