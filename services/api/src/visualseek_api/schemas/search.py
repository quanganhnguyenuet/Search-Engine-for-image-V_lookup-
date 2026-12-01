from typing import Any, Literal

from pydantic import BaseModel, Field, model_serializer


class TextSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=300)
    brand_id: str | None = Field(default=None, max_length=120)
    # Replay each retrieval channel for the technical trace: a second Qdrant request.
    branch_scores: bool = False


class SimilarityRequest(BaseModel):
    """The image cosines a text search leaves out, asked for when a result is opened."""

    query: str = Field(min_length=1, max_length=300)
    asset_ids: list[str] = Field(min_length=1, max_length=50)


class SimilarityResponse(BaseModel):
    image: dict[str, float | None]


class RankedScore(BaseModel):
    rank: int
    score: float


class SearchScores(BaseModel):
    dense: RankedScore | None
    sparse: RankedScore | None
    graph_prefetch: RankedScore | None
    graph: float | None
    category: float | None = None
    img: float | None
    rrf: float


class TraceNode(BaseModel):
    id: str
    label: str


class TraceEvidence(BaseModel):
    field: str
    text: str


class TraceEdge(BaseModel):
    entity_id: str
    source_entity_id: str
    source: str | None
    confidence: float | None
    reviewed: bool
    evidence: list[TraceEvidence]


class TraceValue(TraceNode):
    kind: str
    origin_edges: list[TraceEdge]
    target_edges: list[TraceEdge]


class TraceCue(BaseModel):
    relation: str
    cue: str


class TraceNegation(BaseModel):
    cue: str
    applied: bool
    reason: Literal["no_targets", "no_origin", "not_searched"] | None
    # Excluded items that matched no target, so nothing was left out for them.
    unapplied: list[str] = []


class TraceWithout(BaseModel):
    """A query for medicine without a substance. "verified" results are drugs the catalogue
    does not record with it, which does not prove they are free of it."""

    ingredients: list[str]
    verified: bool  # False: the condition could not be checked, so nothing is returned
    unlisted: int = 0  # drugs left out because none of their ingredients is recorded


class TraceCategoryRef(BaseModel):
    id: str
    label: str


class TraceCategory(BaseModel):
    source: Literal["lexicon", "knn", "mixed"] | None
    categories: list[TraceCategoryRef]
    matches: list[dict[str, Any]]
    tiers: list[str]
    ignored_tiers: list[dict[str, str]]
    segments: list[dict[str, Any]] = []
    groups: list[str] = []


class TraceTypeRequest(BaseModel):
    brand: str
    include: list[str]
    exclude: list[str]
    named: list[str] = []
    of: int
    kept: int
    # absent: the type exists in the catalogue but the brand has none of it (no product kept);
    # category: no product of the type, but some of the brand's products share its category.
    status: Literal["none", "no_match", "no_narrowing", "filtered", "category", "absent"]


class SearchTrace(BaseModel):
    version: Literal[1]
    relation: str | None
    cue: str | None
    mode: Literal["shared_value", "value_filter"] | None
    origins: list[TraceNode]
    values: list[TraceValue]
    targets: list[TraceNode]
    excluded: list[TraceNode]
    brand_filter: TraceNode | None
    unsupported_cues: list[TraceCue]
    negation: TraceNegation | None
    category: TraceCategory | None = None
    type_requests: list[TraceTypeRequest] = []
    without: TraceWithout | None = None
    status: Literal[
        "clarification",
        "out_of_scope",
        "expanded",
        "no_target",
        "no_edge",
        "no_origin",
        "unsupported_relation",
        "category",
        "content",
    ]
    channels: dict[str, Literal["ready", "inactive", "unavailable", "not_requested"]]


class Similarity(BaseModel):
    """Exact cosines of the query against this image (L2-normalised vectors, so dot = cosine)."""

    text: float  # bge-m3: query vs the description text that was embedded
    image: float | None  # SigLIP2: query text vs the image itself


def _drop_empty_media_urls(data: dict[str, Any]) -> dict[str, Any]:
    for key in ("thumb_url", "detail_url", "full_url"):
        if data.get(key) is None:
            data.pop(key, None)
    return data


class SearchHit(BaseModel):
    asset_id: str
    score: float
    scores: SearchScores
    similarity: Similarity | None = None
    description: str | None = None
    page_url: str | None = None
    entity_ids: list[str]
    brand_ids: list[str] | None = None
    image_path: str | None = None
    page_title: str | None = None
    domain: str | None = None
    categories: list[str] = []
    market_tiers: list[str] = []
    entity_names: list[str] = []
    image_url: str
    thumb_url: str | None = None
    detail_url: str | None = None
    full_url: str | None = None

    @model_serializer(mode="wrap")
    def _serialize(self, handler):
        return _drop_empty_media_urls(handler(self))


class ProductMatch(BaseModel):
    """A product the query image looks like: its images among the closest ones, scored."""

    entity_id: str
    name: str
    score: float  # best cosine + half the mean of its best 3 (not a cosine)
    best_cosine: float
    images: int
    asset_id: str
    image_url: str
    thumb_url: str | None = None
    detail_url: str | None = None
    full_url: str | None = None

    @model_serializer(mode="wrap")
    def _serialize(self, handler):
        return _drop_empty_media_urls(handler(self))


class ImageSearchResponse(BaseModel):
    mode: Literal["image"] = "image"
    # upload: an image sent by the user; similar: an image of the collection
    source: Literal["upload", "similar"]
    source_asset_id: str | None = None
    # Hit scores are SigLIP2 image-to-image cosines (scores.img).
    results: list[SearchHit]
    products: list[ProductMatch]
    # The best product leads the runner-up clearly, so its images fill the page.
    confident: bool
    margin: float | None
    best_cosine: float | None
    # Nothing in the collection looks much like the query.
    weak_match: bool
    timings: dict[str, float]


class ComposedHit(SearchHit):
    # The image shows a product the words name.
    named: bool = False


class ComposedSearchResponse(BaseModel):
    """Text + image to image search."""

    mode: Literal["composed"] = "composed"
    query: str
    # scores.img: cosine to the query picture; similarity: cosines of the words; score: the
    # fused value the page is ordered by.
    results: list[ComposedHit]
    products: list[ProductMatch]  # score is fused; best_cosine is the picture's
    confident: bool
    margin: float | None
    best_cosine: float | None
    weak_match: bool
    # What the words point at (products, brands, graph values), and how many products that
    # lifts or leaves out.
    named: list[TraceNode]
    named_products: int
    excluded_products: int
    without: TraceWithout | None = None
    timings: dict[str, float]


class OriginAnswerProduct(TraceNode):
    # Empty: the graph records no origin for this product.
    origins: list[TraceNode]
    reviewed: bool  # every ORIGIN edge shown was checked by a person


class OriginAnswer(BaseModel):
    """The origin of the products a query asks about ("X xuất xứ ở đâu")."""

    products: list[OriginAnswerProduct]


class DrugRedirect(BaseModel):
    """Sensitive medicine query on the general page: route to /thuoc where cautions exist."""

    audiences: list[str]
    query: str


class TextSearchResponse(BaseModel):
    query: str
    origin_answer: OriginAnswer | None = None
    drug_redirect: DrugRedirect | None = None
    results: list[SearchHit]
    out_of_scope: bool
    clarification: list[dict[str, Any]] | None
    plan: dict[str, Any]
    trace: SearchTrace
    timings: dict[str, float]
    cache: dict[str, bool]
    graph_fingerprint: str
