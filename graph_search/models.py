"""Public query parameters and JSON response shapes."""
from pydantic import BaseModel, ConfigDict, Field


class SearchParams(BaseModel):
    sample: str | None = Field(None, max_length=200)
    source: str | None = Field(None, max_length=300)
    uid: str | None = Field(None, max_length=200)
    distinct_samples: bool = False
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True,
                              allow_inf_nan=False)

    q: str | None = Field(None, min_length=1, max_length=200)
    property: str | None = Field(None, min_length=1, max_length=100)
    unit: str | None = Field(None, min_length=1, max_length=100)
    value_min: float | None = None
    value_max: float | None = None
    medium: str | None = Field(None, min_length=1, max_length=100)
    temperature_min: float | None = None
    temperature_max: float | None = None
    limit: int = Field(20, ge=1, le=100)
    offset: int = Field(0, ge=0)


class Sample(BaseModel):
    uid: str
    name: str | None = None
    kind: str | None = None


class Component(BaseModel):
    uid: str
    name: str | None = None
    canonical_smiles: str | None = None
    fraction: float | None = None
    fraction_kind: str | None = None


class Condition(BaseModel):
    model_config = ConfigDict(extra='allow')  # Preserve additional reported conditions.
    uid: str
    medium: str | None = None
    temperature_c: float | None = None
    salinity_mg_l: float | None = None
    ph: float | None = None


class Source(BaseModel):
    uid: str
    identifier: str | None = None
    url: str | None = None
    title: str | None = None


class CatalogEvidence(BaseModel):
    uid: str
    name: str | None = None
    match_type: str | None = None
    reference_match_type: str | None = None
    raw_record_uid: str | None = None
    source_url: str | None = None
    source_locator: str | None = None


class ReportedValue(BaseModel):
    model_config = ConfigDict(extra='allow')
    uid: str
    raw_value: str | None = None
    raw_unit: str | None = None


class NameMatch(BaseModel):
    kind: str
    uid: str
    name: str


class Measurement(BaseModel):
    measurement_uid: str
    sample: Sample | None
    components: list[Component]
    sample_name_reported: str | None
    property_code: str
    value: float | None
    unit: str | None
    value_cat: str | None = None
    normalization_status: str | None
    is_calculated: bool | None
    record_kind: str | None
    conditions: list[Condition]
    sources: list[Source]
    source_locator: str | None
    catalog_evidence: list[CatalogEvidence]
    reported_values: list[ReportedValue]
    name_matches: list[NameMatch] = Field(default_factory=list)


class SearchPage(BaseModel):
    items: list[Measurement]
    limit: int
    offset: int
    has_more: bool
    applied_filters: dict = Field(default_factory=dict)
