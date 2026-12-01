"""Corpus images. Public: <img> tags cannot send a token, and the sign-in page shows examples."""

import re
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, RedirectResponse, Response

from visualseek_api.api.routes.search import loaded_service
from visualseek_api.application.s3_storage import (
    ImageVariant,
    get_s3_storage,
    guess_content_type,
    original_key,
)
from visualseek_api.application.thumbnails import (
    ALLOWED_EDGES,
    DETAIL_EDGE,
    THUMB_EDGE,
    thumbnail,
    thumbnail_from_bytes,
    thumbnail_path,
)
from visualseek_api.core.config import Settings, get_settings
from visualseek_api.core.errors import ApplicationError

router = APIRouter()
ASSET_ID = re.compile(r"^[0-9a-f]{64}$")


@router.get("/images/{asset_id}", summary="Serve a corpus image")
async def image(
    asset_id: str,
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    w: int | None = None,
) -> Response:
    """The original image, ``?w=480`` WebP for grids, or ``?w=1200`` WebP for detail dialogs."""
    if not ASSET_ID.match(asset_id):
        raise ApplicationError("Invalid asset id.", code="invalid_asset_id")
    if w is not None and w not in ALLOWED_EDGES:
        # Fixed sizes only: the route is public, and arbitrary sizes would fill the disk cache.
        raise ApplicationError(
            f"Allowed thumbnail widths are {ALLOWED_EDGES}.", code="invalid_width"
        )
    service = loaded_service(request)
    path = service.image_file(asset_id)
    admin = getattr(request.app.state, "admin", None)
    if path is None and admin is not None:
        # An image of a CSV import that is not in the collection yet (admin thumbnails).
        path = admin.imports.staged_file(asset_id)
    variant: ImageVariant = (
        "orig" if w is None else ("thumb" if w == THUMB_EDGE else "detail")
    )
    s3 = get_s3_storage(settings)
    # Only S3 needs the asset tables; without it any service that can find the file will do.
    known = s3 is not None and (
        asset_id in service.image_paths or asset_id in service.upload_paths
    )
    if (
        s3 is not None
        and known
        and s3.has_synced(asset_id, variant=variant, has_local_fallback=path is not None)
    ):
        cache_ttl = 86400 if s3.public_url else 3600
        return RedirectResponse(
            url=s3.url_for(asset_id, variant=variant),
            status_code=status.HTTP_307_TEMPORARY_REDIRECT,
            headers={"Cache-Control": f"public, max-age={cache_ttl}"},
        )
    cache_dir = Path(settings.thumbs_dir)
    if path is None and w == DETAIL_EDGE and s3 is not None and known:
        # Headless machine without local files: serve from local cache or shrink once from S3.
        cached = thumbnail_path(cache_dir, asset_id, DETAIL_EDGE)
        if cached.exists():
            return FileResponse(
                cached, media_type="image/webp", headers={"Cache-Control": "public, max-age=86400"}
            )
        fetched = await run_in_threadpool(s3.get_bytes, original_key(asset_id))
        if fetched is not None:
            raw, ctype = fetched
            body, out_type, _ = await run_in_threadpool(
                thumbnail_from_bytes, raw, asset_id, cache_dir, DETAIL_EDGE, ctype
            )
            s3.upload_detail_async(asset_id, body, content_type=out_type)
            return Response(
                content=body,
                media_type=out_type,
                headers={"Cache-Control": "public, max-age=86400"},
            )
        return RedirectResponse(
            url=s3.url_for(asset_id, variant="orig"),
            status_code=status.HTTP_307_TEMPORARY_REDIRECT,
            headers={"Cache-Control": "public, max-age=3600"},
        )
    if path is None:
        raise ApplicationError(
            "Image not found.", code="not_found", status_code=status.HTTP_404_NOT_FOUND
        )
    media_type = None
    if w is not None:
        small = await run_in_threadpool(thumbnail, path, asset_id, cache_dir, w)
        if small != path:
            if w == DETAIL_EDGE and s3 is not None and known:
                s3.upload_detail_async(asset_id, small.read_bytes(), content_type="image/webp")
            path, media_type = small, "image/webp"
        elif w == DETAIL_EDGE and s3 is not None and known:
            raw = path.read_bytes()
            s3.upload_detail_async(asset_id, raw, content_type=guess_content_type(path, raw))
    return FileResponse(
        path, media_type=media_type, headers={"Cache-Control": "public, max-age=86400"}
    )
