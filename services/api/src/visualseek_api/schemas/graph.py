from typing import Literal

from pydantic import BaseModel

NodeType = Literal["entity", "brand", "category", "purpose", "ingredient", "model", "place"]


class GraphNode(BaseModel):
    id: str
    label: str
    type: NodeType
    # origin: the entity the query started from; seed: a result entity; sibling: a neighbour
    # added for context; value: a brand, category, purpose... shared by entities.
    role: Literal["origin", "seed", "sibling", "value"]
    degree: int
    props: dict[str, str | int]


class GraphEdge(BaseModel):
    id: str
    source: str
    target: str
    rel: str
    origin: str | None = None
    confidence: float | None = None
    reviewed: bool | None = None


class GraphSubgraph(BaseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    truncated: bool


# The overview page (application/graph_explore.py).


class ExploreNode(BaseModel):
    id: str
    # root: the whole graph; group: a top-level category (or the products without one).
    kind: NodeType | Literal["root", "group"]
    label: str
    # How many nodes hang below it, not counting the one it was reached from.
    children: int
    # The relation to the node it hangs below, and whether a person has checked it.
    rel: str | None = None
    reviewed: bool | None = None
    detail: str | None = None
    thumb: str | None = None  # image asset id of a product


class ExplorePage(BaseModel):
    node: ExploreNode
    children: list[ExploreNode]
    total: int
    offset: int
    next: int | None


class GraphOverview(BaseModel):
    products: int
    uncategorised: int
    top_categories: int
    values: dict[str, int]
    relations: dict[str, int]
