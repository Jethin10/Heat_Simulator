from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class InterventionModel(ApiModel):
    tool: Literal["tree", "water", "roof", "pavement", "green"]
    cells: list[int] = Field(min_length=1)
    magnitude: float = Field(default=1.0, gt=0, le=10)
    building_id: int | None = None


class SimulateRequest(ApiModel):
    block_id: str
    kernel_version: int
    interventions: list[InterventionModel] = Field(default_factory=list, max_length=500)
    return_fields: list[Literal["t_air", "t_surf", "mrt", "utci", "exposure", "wind"]] = Field(
        default_factory=lambda: ["t_air", "exposure"]
    )


class ConstraintsModel(ApiModel):
    budget_paise: int = Field(ge=0)
    water_lpd: int = Field(ge=0)
    land_m2: int = Field(ge=0)


class OptimizeRequest(ApiModel):
    block_id: str
    constraints: ConstraintsModel
    objectives: list[Literal["exposure", "cost", "water", "land"]] = Field(
        default_factory=lambda: ["exposure", "cost", "water", "land"]
    )
    population: int = Field(default=120, ge=20, le=300)
    generations: int = Field(default=80, ge=1, le=200)
    seed: int = 42
    fixed_interventions: list[InterventionModel] = Field(default_factory=list, max_length=500)


class ExportRequest(ApiModel):
    block_id: str
    portfolio: list[InterventionModel] = Field(default_factory=list, max_length=500)
    format: Literal["pdf", "geojson", "csv"]
    include: list[Literal["plan", "justifications", "validation", "methods"]] = Field(
        default_factory=lambda: ["plan", "justifications", "methods"]
    )
