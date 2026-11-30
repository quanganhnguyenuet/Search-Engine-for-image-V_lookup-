"""Corpus images. Public: <img> tags cannot send a token, and the sign-in page shows examples."""

import re
from pathlib import Path

from fastapi import APIRouter, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, RedirectResponse, Response

from visualseek_api.api.routes.search import loaded_service
from visualseek_api.application.s3_storage import get_s3_storage
from visualseek_api.application.thumbnails import THUMB_EDGE, thumbnail
from visualseek_api.core.config import get_settings
from visualseek_api.core.errors import ApplicationError

router = APIRouter()
ASSET_ID = re.compile(r"^[0-9a-f]{64}$")


@router.get("/images/{asset_id}", summary="Serve a corpus image")
async def image(asset_id: str, request: Request, w: int | None = None) -> Response:
    """The original image, or with ``?w=480`` its small WebP copy for grids."""
    if not ASSET_ID.match(asset_id):
        raise ApplicationError("Invalid asset id.", code="invalid_asset_id")
    if w is not None and w != THUMB_EDGE:
        # One size only: the route is public, and every size would fill the disk cache.
        raise ApplicationError(f"The only thumbnail width is {THUMB_EDGE}.", code="invalid_width")
    service = loaded_service(request)
    settings = get_settings()
    path = service.image_file(asset_id)
    admin = getattr(request.app.state, "admin", None)
    if path is None and admin is not None:
        # An image of a CSV import that is not in the collection yet (admin thumbnails).
        path = admin.imports.staged_file(asset_id)
    s3 = get_s3_storage(settings)
    if (
        s3 is not None
        and (asset_id in service.image_paths or asset_id in service.upload_paths)
        and s3.has_synced(asset_id, thumb=w is not None, has_local_fallback=path is not None)
    ):
        cache_ttl = 86400 if s3.public_url else 3000
        return RedirectResponse(
            url=s3.url_for(asset_id, thumb=w is not None),
            status_code=status.HTTP_307_TEMPORARY_REDIRECT,
            headers={"Cache-Control": f"public, max-age={cache_ttl}"},
        )
    if path is None:
        raise ApplicationError(
            "Image not found.", code="not_found", status_code=status.HTTP_404_NOT_FOUND
        )
    media_type = None
    if w is not None:
        cache_dir = Path(settings.thumbs_dir)
        small = await run_in_threadpool(thumbnail, path, asset_id, cache_dir)
        if small != path:
            path, media_type = small, "image/webp"
    return FileResponse(
        path, media_type=media_type, headers={"Cache-Control": "public, max-age=86400"}
    )
