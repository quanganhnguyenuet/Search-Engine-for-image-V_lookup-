import json
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Query, Request, status

from visualseek_api.application.graph_explore import MAX_PAGE, GraphExplorer, UnknownNode
from visualseek_api.application.graph_view import MAX_SEEDS
from visualseek_api.core.errors import ApplicationError
from visualseek_api.schemas.graph import ExploreNode, ExplorePage, GraphOverview, GraphSubgraph

router = APIRouter()
TAXONOMY = Path(__file__).resolve().parents[6] / "graph/taxonomy-v1.json"


def _service(request: Request):
    service = getattr(request.app.state, "search", None)
    if service is None:
        raise ApplicationError(
            "Search is not loaded; start the API with SEARCH_ENABLED=true.",
            code="search_unavailable",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    return service


def _explorer(request: Request) -> GraphExplorer:
    """Built once per loaded search service: a release loads a new one."""
    service = _service(request)
    explorer = getattr(service, "graph_explorer", None)
    if explorer is None:
        taxonomy = json.loads(TAXONOMY.read_text(encoding="utf-8")) if TAXONOMY.exists() else None
        index = getattr(service, "admin_index", None)
        explorer = GraphExplorer(
            service.graph_view, taxonomy, index.images if index is not None else None
        )
        service.graph_explorer = explorer
    return explorer


def _unknown(error: UnknownNode) -> ApplicationError:
    return ApplicationError(
        f"Unknown graph node: {error.args[0]}", code="not_found", status_code=404
    )


@router.get("/graph/subgraph", response_model=GraphSubgraph, summary="Entity relations")
def subgraph(
    request: Request,
    ids: Annotated[list[str] | None, Query(alias="id", max_length=MAX_SEEDS)] = None,
    origins: Annotated[list[str] | None, Query(alias="origin", max_length=10)] = None,
    siblings: Annotated[int, Query(ge=0, le=8)] = 0,
    shared_only: bool = False,
) -> GraphSubgraph:
    """Nodes and edges around the given entities, from the snapshot the search runs on."""
    service = _service(request)
    if not ids and not origins:
        raise ApplicationError("Pass at least one id or origin.", code="invalid_graph_request")
    return GraphSubgraph(**service.graph_view.subgraph(ids or [], origins, siblings, shared_only))


@router.get("/graph/overview", response_model=GraphOverview, summary="Size of the graph")
def overview(request: Request) -> GraphOverview:
    return GraphOverview(**_explorer(request).overview())


@router.get("/graph/explore", response_model=ExplorePage, summary="The nodes below a node")
def explore(
    request: Request,
    node_id: Annotated[str, Query(alias="id", max_length=200)] = "root",
    view: Annotated[str, Query(max_length=20)] = "category",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 20,
    query: Annotated[str, Query(alias="q", max_length=100)] = "",
    exclude: Annotated[str | None, Query(max_length=200)] = None,
) -> ExplorePage:
    try:
        page = _explorer(request).children(node_id, view, offset, limit, query, exclude)
    except UnknownNode as error:
        raise _unknown(error) from error
    return ExplorePage(**page)


@router.get("/graph/find", response_model=list[ExploreNode], summary="Find a node by name")
def find(
    request: Request,
    query: Annotated[str, Query(alias="q", min_length=1, max_length=100)],
    limit: Annotated[int, Query(ge=1, le=50)] = 12,
) -> list[ExploreNode]:
    return [ExploreNode(**node) for node in _explorer(request).find(query, limit)]
