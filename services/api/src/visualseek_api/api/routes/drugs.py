import asyncio
import time
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile, status

from visualseek_api.api.routes.search import image_ready, loaded_service, read_upload
from visualseek_api.application.search import SearchService
from visualseek_api.core.config import Settings, get_settings
from visualseek_api.core.errors import ApplicationError
from visualseek_api.schemas.drugs import (
    DrugFacetsResponse,
    DrugImageSearchResponse,
    DrugSearchRequest,
    DrugSearchResponse,
    Section,
)

router = APIRouter()


def drug_service(request: Request) -> SearchService:
    service = loaded_service(request)
    if not service.categories:
        raise ApplicationError(
            "The drug catalogue needs entity_categories.json.",
            code="drugs_unavailable",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    return service


def with_images(service: SearchService, cards: list[dict]) -> list[dict]:
    return [{**card, "images": [image_of(service, a) for a in card["asset_ids"]]} for card in cards]


def image_of(service: SearchService, asset_id: str) -> dict:
    payload = service.pipeline.payloads.get(asset_id) or {}
    return {
        "asset_id": asset_id,
        "image_url": f"/api/v1/images/{asset_id}",
        "domain": payload.get("domain"),
        **service.details.get(asset_id, {}),
    }


@router.post("/drugs/search", response_model=DrugSearchResponse, summary="Search one drug section")
async def search_drugs(body: DrugSearchRequest, request: Request) -> dict:
    service = drug_service(request)
    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(
        service.executor,
        service.search_drugs,
        body.query.strip(),
        body.section,
        body.groups,
        body.forms,
    )
    trace = result["trace"]
    return {
        "query": result["query"],
        "section": body.section,
        "drugs": with_images(service, result["cards"]),
        "relation": trace["relation"],
        "matched": [value["label"] for value in trace["values"]],
        "audience": result["audience"],
        "fuzzy_name": bool(result["plan"].get("dense_seed")),
        "outside_scope": result.get("outside_scope") or [],
        "out_of_scope": result["out_of_scope"],
        "no_target": trace["status"] == "no_target",
        "clarification": result["clarification"],
        "without": trace.get("without"),
        "timings": result["timings"],
    }


@router.post(
    "/drugs/search/image",
    response_model=DrugImageSearchResponse,
    summary="Search one drug section with a photo",
)
async def search_drug_image(
    request: Request,
    file: Annotated[UploadFile, File()],
    settings: Annotated[Settings, Depends(get_settings)],
    section: Annotated[Section, Form()] = "medicine",
    groups: Annotated[list[str] | None, Form(max_length=8)] = None,
    forms: Annotated[list[str] | None, Form(max_length=12)] = None,
) -> dict:
    started = time.perf_counter()
    drug_service(request)
    service = image_ready(request)
    image, decode_ms = await read_upload(file, settings)
    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(
        service.executor, service.search_drug_image, image, section, groups, forms
    )
    result["timings"]["decode"] = round(decode_ms, 2)
    result["timings"]["total"] = round((time.perf_counter() - started) * 1000, 2)
    return {**result, "section": section, "drugs": with_images(service, result["cards"])}


@router.get("/drugs/facets", response_model=DrugFacetsResponse, summary="Drug filters")
async def facets(request: Request) -> dict:
    service = drug_service(request)
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(service.executor, service.drug_facets)
