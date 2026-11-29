import io

import numpy as np
import pytest

from visualseek_retrieval.image_search import (
    ImageSearchSettings,
    InvalidImage,
    rank_images,
    read_query_image,
)

Image = pytest.importorskip("PIL.Image")


def unit(*values: float) -> np.ndarray:
    v = np.array(values, dtype=np.float32)
    return v / np.linalg.norm(v)


def corpus(rows: dict[str, tuple[str, np.ndarray]]):
    ids = list(rows)
    img = np.stack([rows[a][1] for a in ids])
    product = {a: rows[a][0] for a in ids}
    return img, ids, product


def angle(cos: float) -> np.ndarray:
    """A 2-d unit vector at the given cosine to (1, 0)."""
    return unit(cos, float(np.sqrt(1 - cos**2)))


QUERY = unit(1.0, 0.0)
SETTINGS = ImageSearchSettings(top_k=4, lead_slots=2, other_slots=1, products=3)


def test_a_clear_best_product_fills_the_page() -> None:
    img, ids, product = corpus(
        {
            "a1": ("A", angle(0.99)),
            "b1": ("B", angle(0.90)),
            "a2": ("A", angle(0.89)),
            "a3": ("A", angle(0.88)),
            "a4": ("A", angle(0.87)),
        }
    )

    ranking = rank_images(img, ids, QUERY, product.get, SETTINGS)

    assert ranking.confident
    assert [a for a, _ in ranking.hits] == ["a1", "a2", "a3", "a4"]
    assert [p.entity_id for p in ranking.products] == ["A", "B"]
    assert ranking.products[0].images == 4


def test_close_products_share_the_page() -> None:
    img, ids, product = corpus(
        {
            "a1": ("A", angle(0.95)),
            "b1": ("B", angle(0.949)),
            "a2": ("A", angle(0.94)),
            "a3": ("A", angle(0.93)),
            "b2": ("B", angle(0.92)),
            "c1": ("C", angle(0.91)),
        }
    )

    ranking = rank_images(img, ids, QUERY, product.get, SETTINGS)

    assert not ranking.confident
    assert [a for a, _ in ranking.hits] == ["a1", "a2", "b1", "c1"]


def test_few_products_fill_the_rest_with_their_images() -> None:
    img, ids, product = corpus(
        {
            "a1": ("A", angle(0.95)),
            "b1": ("B", angle(0.949)),
            "a2": ("A", angle(0.94)),
            "a3": ("A", angle(0.93)),
        }
    )

    ranking = rank_images(img, ids, QUERY, product.get, SETTINGS)

    assert sorted(a for a, _ in ranking.hits) == ["a1", "a2", "a3", "b1"]


def test_hidden_excluded_and_copies_are_never_shown() -> None:
    img, ids, product = corpus(
        {
            "copy": ("A", angle(0.999)),
            "self": ("A", angle(1.0)),
            "hidden": ("A", angle(0.98)),
            "a1": ("A", angle(0.90)),
            "b1": ("B", angle(0.50)),
        }
    )
    product["hidden"] = None

    ranking = rank_images(img, ids, QUERY, product.get, SETTINGS, exclude=["self"], hide_above=0.99)

    assert [a for a, _ in ranking.hits] == ["a1", "b1"]
    assert ranking.best_cosine == pytest.approx(0.90, abs=1e-3)


def test_plain_order_and_weak_match() -> None:
    img, ids, product = corpus(
        {"a1": ("A", angle(0.70)), "b1": ("B", angle(0.69)), "a2": ("A", angle(0.68))}
    )
    plain = ImageSearchSettings(top_k=3, group_by_product=False)

    ranking = rank_images(img, ids, QUERY, product.get, plain)

    assert [a for a, _ in ranking.hits] == ["a1", "b1", "a2"]
    assert ranking.weak


def test_nothing_searchable() -> None:
    img, ids, _ = corpus({"a1": ("A", angle(0.9))})

    ranking = rank_images(img, ids, QUERY, lambda _: None, SETTINGS)

    assert ranking.hits == [] and ranking.products == [] and ranking.weak


def encoded(image, fmt: str, **save) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, fmt, **save)
    return buffer.getvalue()


def test_read_query_image_decodes_formats_to_rgb() -> None:
    rgba = Image.new("RGBA", (300, 200), (10, 20, 30, 128))
    for fmt in ("PNG", "WEBP"):
        image = read_query_image(encoded(rgba, fmt))
        assert (image.mode, image.size) == ("RGB", (300, 200))
    big = read_query_image(encoded(Image.new("RGB", (4000, 3000), "red"), "JPEG"))
    assert big.mode == "RGB" and min(big.size) >= 448  # decoded smaller, never below 448


def test_read_query_image_applies_exif_rotation() -> None:
    exif = Image.Exif()
    exif[0x0112] = 6
    image = read_query_image(encoded(Image.new("RGB", (400, 200)), "JPEG", exif=exif))
    assert image.size == (200, 400)


@pytest.mark.parametrize(
    "data",
    [b"not an image", encoded(Image.new("RGB", (20, 20)), "PNG"), b""],
)
def test_read_query_image_refuses_junk_and_tiny(data: bytes) -> None:
    with pytest.raises(InvalidImage):
        read_query_image(data)


def test_multi_entity_image_ranks_all_products_without_duplicate_hits() -> None:
    img = np.stack([angle(0.99), angle(0.85)])
    ids = ["shared", "only_b"]
    owners = {"shared": ["A", "B"], "only_b": ["B"]}

    ranking = rank_images(img, ids, QUERY, owners.get, SETTINGS)

    by_id = {p.entity_id: p for p in ranking.products}
    assert set(by_id) == {"A", "B"}
    assert by_id["B"].images == 2 and by_id["B"].best_cosine == pytest.approx(0.99, abs=1e-3)
    assert [a for a, _ in ranking.hits] == ["shared", "only_b"]
