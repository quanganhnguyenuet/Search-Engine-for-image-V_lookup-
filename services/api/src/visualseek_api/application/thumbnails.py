"""Small WebP copies of corpus images for grids, cached on disk.

Originals average about 200 KB (a few are several MB) and travel up the demo machine's uplink,
while a grid cell only needs a few hundred pixels. The cache key is the asset id, a content
hash, so a cached file never goes stale.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import structlog

# Longest edge in pixels; the aspect ratio is kept and small images are never enlarged.
THUMB_EDGE = 480
DETAIL_EDGE = 1200
ALLOWED_EDGES = (THUMB_EDGE, DETAIL_EDGE)
QUALITY = 78
DETAIL_QUALITY = 82
# An original this small is already cheap to send.
SMALL_BYTES = 30 * 1024
DETAIL_SMALL_BYTES = 120 * 1024


def _limits_for(edge: int) -> tuple[int, int]:
    if edge > THUMB_EDGE:
        return DETAIL_SMALL_BYTES, DETAIL_QUALITY
    return SMALL_BYTES, QUALITY


def thumbnail_path(cache_dir: Path, asset_id: str, edge: int = THUMB_EDGE) -> Path:
    return cache_dir / str(edge) / asset_id[:2] / f"{asset_id}.webp"


def thumbnail(source: Path, asset_id: str, cache_dir: Path, edge: int = THUMB_EDGE) -> Path:
    """Resized WebP copy of ``source``; ``source`` itself when small or unreadable."""
    target = thumbnail_path(cache_dir, asset_id, edge)
    if target.exists():
        return target
    small_bytes, quality = _limits_for(edge)
    try:
        if source.stat().st_size <= small_bytes:
            return source
        _write(source, target, edge=edge, quality=quality)
    except Exception as error:  # unreadable format, huge pixel count, full disk, no Pillow
        structlog.get_logger(__name__).warning(
            "thumbnail_failed", asset_id=asset_id, edge=edge, error=str(error)[:200]
        )
        # Another request may have written it meanwhile (Windows refuses to replace an open file).
        return target if target.exists() else source
    return target


def thumbnail_from_bytes(
    data: bytes,
    asset_id: str,
    cache_dir: Path,
    edge: int = DETAIL_EDGE,
    fallback_content_type: str = "application/octet-stream",
) -> tuple[bytes, str, bool]:
    """Resize raw image bytes (e.g. fetched from S3 on a machine without local corpus files),
    caching the WebP copy under ``cache_dir``. Returns ``(bytes, content_type, was_resized)``."""
    target = thumbnail_path(cache_dir, asset_id, edge)
    if target.exists():
        return target.read_bytes(), "image/webp", True
    small_bytes, quality = _limits_for(edge)
    if len(data) <= small_bytes:
        return data, fallback_content_type, False
    try:
        _write_bytes(data, target, edge=edge, quality=quality)
        return target.read_bytes(), "image/webp", True
    except Exception as error:
        structlog.get_logger(__name__).warning(
            "thumbnail_bytes_failed", asset_id=asset_id, edge=edge, error=str(error)[:200]
        )
        if target.exists():
            return target.read_bytes(), "image/webp", True
        return data, fallback_content_type, False


def _save_webp(image_obj, target: Path, edge: int, quality: int) -> None:
    from PIL import Image, ImageOps

    image_obj.draft("RGB", (edge, edge))  # JPEG: decode at a smaller scale
    # Browsers rotate the original by its EXIF tag; the copy must look the same.
    frame = ImageOps.exif_transpose(image_obj)
    # A colour profile only fits the pixels it was made for, not a converted CMYK image.
    profile = frame.info.get("icc_profile") if frame.mode in ("RGB", "RGBA") else None
    transparent = frame.mode in ("RGBA", "LA", "PA") or "transparency" in frame.info
    mode = "RGBA" if transparent else "RGB"
    if frame.mode != mode:
        frame = frame.convert(mode)
    frame.thumbnail((edge, edge), Image.Resampling.LANCZOS)

    target.parent.mkdir(parents=True, exist_ok=True)
    # Written beside the target and renamed, so a reader never sees half a file.
    handle, name = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
    os.close(handle)
    temporary = Path(name)
    try:
        frame.save(temporary, "WEBP", quality=quality, icc_profile=profile)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def _write(source: Path, target: Path, edge: int = THUMB_EDGE, quality: int = QUALITY) -> None:
    from PIL import Image

    with Image.open(source) as image:
        _save_webp(image, target, edge=edge, quality=quality)


def _write_bytes(
    data: bytes, target: Path, edge: int = DETAIL_EDGE, quality: int = DETAIL_QUALITY
) -> None:
    import io

    from PIL import Image

    with Image.open(io.BytesIO(data)) as image:
        _save_webp(image, target, edge=edge, quality=quality)
