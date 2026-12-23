"""Site-specific demonstration settings. Applied on process startup."""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Criteria(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    ift_max_mn_m: float | None = Field(default=None, ge=0)
    pour_point_max_c: float | None = None
    salinity_tolerance_percent: float = Field(ge=0, le=100)
    temperature_tolerance_c: float = Field(ge=0)
    ranking_metric: Literal["min", "median"]
    minimum_series_points: int = Field(ge=3)
    allow_extrapolation: bool


criteria = Criteria.model_validate_json(
    Path(__file__).with_name("criteria.json").read_text()
)
