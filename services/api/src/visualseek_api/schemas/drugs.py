from typing import Any, Literal

from pydantic import BaseModel, Field, model_serializer

from visualseek_api.schemas.search import TraceWithout, _drop_empty_media_urls

Section = Literal["medicine", "supplement"]
Audience = Literal["children", "pregnancy", "lactation", "elderly"]


class DrugSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=300)
    # Medicines and food supplements are searched apart: a supplement is not a medicine.
    section: Section = "medicine"
    groups: list[str] | None = Field(default=None, max_length=8)
    forms: list[str] | None = Field(default=None, max_length=12)


class DrugValue(BaseModel):
    """An ingredient or a purpose of a product."""

    id: str
    label: str
    source: str | None
    reviewed: bool  # a person checked this very relation
    matched: bool  # it is what the query asked for


class DrugImage(BaseModel):
    asset_id: str
    image_url: str
    thumb_url: str | None = None
    detail_url: str | None = None
    full_url: str | None = None
    page_url: str | None = None
    domain: str | None = None
    description: str | None = None

    @model_serializer(mode="wrap")
    def _serialize(self, handler):
        return _drop_empty_media_urls(handler(self))


class DrugCautionSource(BaseModel):
    publisher: str
    title: str
    url: str


class DrugCaution(BaseModel):
    """Why a drug is set apart for the people a query names. From a table no pharmacist has
    reviewed: a drug without one is not thereby safe."""

    rule: str
    label: str
    audience: Audience
    reason: str
    sources: list[DrugCautionSource]


class DrugCard(BaseModel):
    entity_id: str
    name: str
    group: str | None
    group_label: str
    group_reviewed: bool
    form: str | None
    form_group: str
    form_label: str
    # Why the product is listed: it is named, it carries the asked purpose or ingredient, it
    # is related through the graph, or only its text and images are close to the query.
    # "image": found by a photo, ``score`` is then the image cosine.
    # "without": nothing written about it names the substance the query leaves out.
    reason: Literal[
        "name", "purpose", "ingredient", "relation", "without", "form", "content", "image"
    ]
    ingredients: list[DrugValue]
    purposes: list[DrugValue]
    images: list[DrugImage]
    score: float
    # Only for a query naming children, pregnancy or breastfeeding.
    cautions: list[DrugCaution] = []


class DrugSearchResponse(BaseModel):
    query: str
    section: Section
    drugs: list[DrugCard]
    # What the graph was asked for ("TREATS": these purposes), None for a content search.
    relation: str | None
    matched: list[str]
    # Who the query asks for. The catalogue does not record what these people may take and
    # the list is not filtered for them: the page must say so.
    audience: list[Audience]
    # The name in the query only resembles a product's: no known name of it was matched.
    fuzzy_name: bool
    # Products the query names that belong to another section or are no drug at all.
    outside_scope: list[str]
    out_of_scope: bool
    no_target: bool
    clarification: list[dict[str, Any]] | None
    # Only for "thuốc không chứa X": the page must say what the list does not prove.
    without: TraceWithout | None = None
    timings: dict[str, float]


class DrugOtherSection(BaseModel):
    """The other section holds a picture closer to the photo than anything in this one."""

    section: Section
    name: str
    best_cosine: float


class DrugImageSearchResponse(BaseModel):
    section: Section
    drugs: list[DrugCard]
    confident: bool
    best_cosine: float | None
    # Nothing in this section looks much like the photo.
    weak_match: bool
    other_section: DrugOtherSection | None
    timings: dict[str, float]


class DrugFacet(BaseModel):
    id: str
    label: str
    products: int


class DrugSectionFacets(BaseModel):
    products: int
    groups: list[DrugFacet]
    forms: list[DrugFacet]


class DrugFacetsResponse(BaseModel):
    medicine: DrugSectionFacets
    supplement: DrugSectionFacets
    complaints: list[DrugFacet]
