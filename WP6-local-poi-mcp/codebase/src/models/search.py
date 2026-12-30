"""Versioned local-search contracts, independent of the MCP transport."""

# Shared contract: Kovan's retrieval implementation produces these results;
# Zong Han's MCP server and client expose and consume them.
# Coordinate changes to filters, result fields and schema versions.

from typing import Annotated, Literal

from pydantic import (
    Field,
    StringConstraints,
    TypeAdapter,
    field_validator,
    model_validator,
)

from src.models.contracts import ContractModel, Coordinates, Timestamp

TOOL_NAME = "search_local_pois"
PROTOCOL_VERSION = "2025-11-25"
INDEX_VERSION = "live-scan/1"

QueryText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=300, pattern=r"\S"
    ),
]
Identifier = Annotated[
    str, StringConstraints(min_length=1, max_length=256, pattern=r"\S")
]
Category = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=100, pattern=r"\S"
    ),
]
Provider = Annotated[
    str, StringConstraints(min_length=1, max_length=128, pattern=r"\S")
]


class SearchLocalPOIsInput(ContractModel):
    query: QueryText | None = None
    domain: Literal["restaurant", "hotel", "attraction"]
    center: Coordinates | None = None
    radius_m: Annotated[int, Field(ge=50, le=50000)] | None = None
    categories: Annotated[list[Category], Field(max_length=20)] = Field(
        default_factory=list, json_schema_extra={"default": []}
    )
    min_rating: Annotated[float, Field(ge=0, le=5)] | None = None
    sources: Annotated[list[Provider], Field(max_length=20)] = Field(
        default_factory=list, json_schema_extra={"default": []}
    )
    freshness_days: Annotated[int, Field(ge=1, le=3650)] | None = None
    limit: Annotated[int, Field(ge=1, le=20)] = 10
    cursor: None = None

    @field_validator("query", mode="before")
    @classmethod
    def bound_raw_query(cls, value):
        if isinstance(value, str) and len(value) > 300:
            raise ValueError("Query exceeds its length limit")
        return value

    @field_validator("categories", mode="before")
    @classmethod
    def bound_raw_categories(cls, values):
        if isinstance(values, list) and any(
            isinstance(value, str) and len(value) > 100 for value in values
        ):
            raise ValueError("Category exceeds its length limit")
        return values

    @field_validator("categories")
    @classmethod
    def unique_categories(cls, values: list[str]) -> list[str]:
        unique = {}
        for value in values:
            unique.setdefault(value.casefold(), value)
        return list(unique.values())

    @field_validator("sources")
    @classmethod
    def unique_sources(cls, values: list[str]) -> list[str]:
        return list(dict.fromkeys(values))

    @model_validator(mode="after")
    def check_location(self) -> "SearchLocalPOIsInput":
        if self.query is None and self.center is None:
            raise ValueError("Either query or center is required")
        if self.radius_m is not None and self.center is None:
            raise ValueError("radius_m requires center")
        return self


class SourceReference(ContractModel):
    provider_id: Provider
    provider_record_id: Identifier | None
    source_observation_id: Identifier


class LocalPOIItemV1(ContractModel):
    poi_id: Identifier
    # Student A proposal (commit 8): "unresolved" means we are not sure whether
    # this is a place of its own (Part A 11.6). Read from the place, never from
    # the decision word. See docs/student-a-proposals.md, change 6.
    status: Literal["normal", "unresolved"]
    name: Annotated[str, StringConstraints(min_length=1, max_length=300)]
    address: Annotated[str, StringConstraints(max_length=500)] | None = None
    phone: Annotated[str, StringConstraints(max_length=80)] | None = None
    coordinates: Coordinates | None = None
    distance_m: Annotated[float, Field(ge=0)] | None = None
    categories: Annotated[list[Category], Field(max_length=32)]
    rating: Annotated[float, Field(ge=0, le=5)] | None = None
    reviews_count: Annotated[int, Field(ge=0)] | None = None
    price_level: Annotated[int, Field(ge=0, le=4)] | None = None
    url: Annotated[str, StringConstraints(max_length=2048)] | None = None
    source_names: Annotated[list[Provider], Field(max_length=20)]
    source_refs: Annotated[list[SourceReference], Field(max_length=20)]
    source_count: Annotated[int, Field(ge=1)]
    last_seen_at: Timestamp
    match_reasons: Annotated[
        list[Literal["text", "category", "distance", "rating", "source", "freshness"]],
        Field(max_length=6),
    ]
    field_provenance: dict[
        Literal[
            "name",
            "address",
            "phone",
            "coordinates",
            "categories",
            "url",
            "rating",
            "reviews_count",
            "price_level",
        ],
        Annotated[list[Identifier], Field(min_length=1, max_length=1)],
    ]

    @model_validator(mode="after")
    def check_sources(self) -> "LocalPOIItemV1":
        refs = [reference.source_observation_id for reference in self.source_refs]
        if len(refs) != len(set(refs)) or self.source_count < len(refs):
            raise ValueError("Source references are inconsistent")
        if any(
            reference.provider_id not in self.source_names
            for reference in self.source_refs
        ):
            raise ValueError("Source names must include the returned references")
        fields = {
            "name",
            "address",
            "phone",
            "coordinates",
            "categories",
            "url",
            "rating",
            "reviews_count",
            "price_level",
        }
        if not set(self.field_provenance) <= fields:
            raise ValueError("Unknown provenance field")
        if any(
            not values or not set(values) <= set(refs)
            for values in self.field_provenance.values()
        ):
            raise ValueError("Field provenance must reference returned evidence")
        return self


class SearchDiagnosticsV1(ContractModel):
    candidate_count: Annotated[int, Field(ge=0)]
    returned_count: Annotated[int, Field(ge=0, le=20)]
    query_ms: Annotated[float, Field(ge=0)]
    index_version: Literal["live-scan/1"] = INDEX_VERSION


class LocalPOISearchV1(ContractModel):
    schema_version: Literal["local-poi-search/1.0"]
    snapshot_id: Identifier
    snapshot_at: Timestamp
    items: Annotated[list[LocalPOIItemV1], Field(max_length=20)]
    next_cursor: None = None
    warnings: Annotated[
        list[Annotated[str, StringConstraints(max_length=100)]], Field(max_length=10)
    ] = Field(default_factory=list)
    diagnostics: SearchDiagnosticsV1

    @model_validator(mode="after")
    def check_items(self) -> "LocalPOISearchV1":
        ids = [item.poi_id for item in self.items]
        if len(ids) != len(set(ids)) or self.diagnostics.returned_count != len(ids):
            raise ValueError("Result counts or identities are inconsistent")
        if any(item.last_seen_at > self.snapshot_at for item in self.items):
            raise ValueError("Search cannot return observations from the future")
        return self


class LocalPOIErrorDetailV1(ContractModel):
    code: Literal[
        "INVALID_FILTER", "DB_UNAVAILABLE", "DEADLINE_EXCEEDED", "INTERNAL_ERROR"
    ]
    message: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    retryable: bool
    field: Annotated[str, StringConstraints(max_length=40)] | None = None


class LocalPOIErrorV1(ContractModel):
    schema_version: Literal["local-poi-error/1.0"]
    error: LocalPOIErrorDetailV1


SearchResponse = LocalPOISearchV1 | LocalPOIErrorV1
SEARCH_RESPONSE_ADAPTER = TypeAdapter(SearchResponse)


def search_error(
    code: str, message: str, *, retryable: bool = False, field: str | None = None
) -> LocalPOIErrorV1:
    return LocalPOIErrorV1(
        schema_version="local-poi-error/1.0",
        error=LocalPOIErrorDetailV1(
            code=code,
            message=message,
            retryable=retryable,
            field=field,
        ),
    )


def input_schema() -> dict:
    schema = SearchLocalPOIsInput.model_json_schema()
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["allOf"] = [
        {
            "anyOf": [
                {
                    "required": ["query"],
                    "properties": {"query": {"type": "string", "pattern": r"\S"}},
                },
                {"required": ["center"], "properties": {"center": {"type": "object"}}},
            ]
        },
        {
            "if": {
                "required": ["radius_m"],
                "properties": {"radius_m": {"type": "integer"}},
            },
            "then": {
                "required": ["center"],
                "properties": {"center": {"type": "object"}},
            },
        },
    ]
    return schema


def output_schema() -> dict:
    schema = SEARCH_RESPONSE_ADAPTER.json_schema()
    schema["oneOf"] = schema.pop("anyOf")
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    return schema
