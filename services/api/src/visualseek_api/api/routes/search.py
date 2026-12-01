import asyncio
import time
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile, status
from fastapi.concurrency import run_in_threadpool

from visualseek_api.application.s3_storage import get_s3_storage
from visualseek_api.application.search import SearchService
from visualseek_api.core.config import Settings, get_settings
from visualseek_api.core.errors import ApplicationError
from visualseek_api.schemas.search import (
    ComposedSearchResponse,
    ImageSearchResponse,
    SimilarityRequest,
    SimilarityResponse,
    TextSearchRequest,
    TextSearchResponse,
)

router = APIRouter()


def loaded_service(request: Request) -> SearchService:
    service = getattr(request.app.state, "search", None)
    if service is None:
        raise ApplicationError(
            "Search is not loaded; start the API with SEARCH_ENABLED=true.",
            code="search_unavailable",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    return service


@router.post("/search/text", response_model=TextSearchResponse, summary="Text to image search")
async def search_text(
    body: TextSearchRequest,
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> TextSearchResponse:
    service = loaded_service(request)
    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(
        service.executor, service.search, body.query.strip(), body.brand_id, body.branch_scores
    )
    decorate(service, result["results"], settings)
    return TextSearchResponse(**result)


@router.post(
    "/search/similarity",
    response_model=SimilarityResponse,
    summary="Query-to-image cosines of some results",
)
async def similarity(body: SimilarityRequest, request: Request) -> dict:
    service = image_ready(request)
    loop = asyncio.get_running_loop()
    image = await loop.run_in_executor(
        service.executor, service.pipeline.image_similarity, body.query.strip(), body.asset_ids
    )
    return {"image": image}


def asset_urls(
    service: SearchService, s3, asset_id: str, has_local_root: bool
) -> dict[str, str]:
    if s3 is None:
        return {"image_url": f"/api/v1/images/{asset_id}"}
    known = asset_id in service.image_paths or asset_id in service.upload_paths
    return s3.media_urls(asset_id, known_asset=known, has_local_fallback=has_local_root)


def _entity_names(service: SearchService) -> dict[str, str]:
    cached = getattr(service, "_entity_names_cache", None)
    if cached is None:
        cached = {e["id"]: e["name"] for e in service.pipeline.graph["entities"]}
        service._entity_names_cache = cached
    return cached


def decorate(
    service: SearchService, hits: list[dict], settings: Settings | None = None
) -> dict[str, str]:
    """Names, image URLs, description and source page of each hit; returns the name table."""
    names = _entity_names(service)
    s3 = get_s3_storage(settings) if settings is not None else None
    has_local = bool(s3 is not None and service.image_root.exists())
    for hit in hits:
        hit["entity_names"] = [names.get(e, e) for e in hit.get("entity_ids") or []]
        hit.update(asset_urls(service, s3, hit["asset_id"], has_local))
        hit.update(service.details.get(hit["asset_id"], {}))
    return names


def image_ready(request: Request) -> SearchService:
    service = loaded_service(request)
    if not service.image_search_ready:
        raise ApplicationError(
            "Search by image needs the SigLIP2 image vectors (img_siglip2.npy).",
            code="image_search_unavailable",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    return service


def image_response(
    service: SearchService, result: dict, started: float, settings: Settings, **source
) -> dict:
    names = decorate(service, result["results"], settings)
    s3 = get_s3_storage(settings)
    has_local = bool(s3 is not None and service.image_root.exists())
    for product in result["products"]:
        product["name"] = names.get(product["entity_id"], product["entity_id"])
        product.update(asset_urls(service, s3, product["asset_id"], has_local))
    result["timings"]["total"] = round((time.perf_counter() - started) * 1000, 2)
    return {**result, **source}


@router.post("/search/image", response_model=ImageSearchResponse, summary="Image to image search")
async def search_image(
    request: Request,
    file: Annotated[UploadFile, File()],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    started = time.perf_counter()
    service = image_ready(request)
    image, decode_ms = await read_upload(file, settings)
    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(service.executor, service.search_image, image)
    result["timings"]["decode"] = round(decode_ms, 2)
    return image_response(service, result, started, settings, source="upload")


async def read_upload(file: UploadFile, settings: Settings) -> tuple:
    """The uploaded picture, decoded, and how long decoding took in milliseconds."""
    from visualseek_retrieval.image_search import InvalidImage, read_query_image

    # One byte past the limit, so an oversized file is refused without reading all of it.
    data = await file.read(settings.search_image_max_bytes + 1)
    if len(data) > settings.search_image_max_bytes:
        raise ApplicationError("The image is too large.", code="image_too_large", status_code=413)
    tick = time.perf_counter()
    try:
        # Decoding is CPU work: keep it off the single GPU thread.
        image = await run_in_threadpool(read_query_image, data)
    except InvalidImage as error:
        raise ApplicationError(str(error), code="invalid_image", status_code=400) from error
    return image, (time.perf_counter() - tick) * 1000


@router.post(
    "/search/composed",
    response_model=ComposedSearchResponse,
    summary="Text + image to image search",
)
async def search_composed(
    request: Request,
    file: Annotated[UploadFile, File()],
    query: Annotated[str, Form(max_length=300)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    started = time.perf_counter()
    service = image_ready(request)
    words = query.strip()
    if not words:
        raise ApplicationError(
            "Add words about the image, or search by the image alone.",
            code="empty_query",
            status_code=422,
        )
    image, decode_ms = await read_upload(file, settings)
    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(service.executor, service.search_composed, image, words)
    result["timings"]["decode"] = round(decode_ms, 2)
    return image_response(service, result, started, settings)


@router.get(
    "/search/similar/{asset_id}",
    response_model=ImageSearchResponse,
    summary="Images that look like an image of the collection",
)
async def search_similar(
    asset_id: str,
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    started = time.perf_counter()
    service = image_ready(request)
    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(service.executor, service.search_similar, asset_id)
    if result is None:
        raise ApplicationError("Unknown image.", code="not_found", status_code=404)
    return image_response(
        service, result, started, settings, source="similar", source_asset_id=asset_id
    )


@router.get("/search/info", summary="Loaded index, graph and settings")
async def search_info(request: Request) -> dict:
    return loaded_service(request).info
