"""Pydantic request/response schemas for the web API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class PrivacyToggleRequest(BaseModel):
    enabled: bool = True
    mode: Literal["redact", "hash"] = "redact"
    columns: list[str] = Field(default_factory=list)


class MissingCodesUpdateRequest(BaseModel):
    enabled: bool = False
    codes: list[str] = Field(default_factory=list)


class PlanRecommendRequest(BaseModel):
    dataset_id: str
    user_input: str = Field(min_length=1, max_length=2000)


class ScaleOverridesUpdateRequest(BaseModel):
    scale_overrides: dict[str, Literal["continuous", "nominal", "ordinal"]] = Field(
        default_factory=dict
    )


class AnalysisExecuteRequest(BaseModel):
    dataset_id: str
    user_input: str = ""
    recommended_protocol_id: str | None = None
    final_protocol_id: str
    outcome: str = ""
    group: str | None = None
    factor2: str | None = None
    paired_by: str | None = None
    predictors: list[str] = Field(default_factory=list)
    variables: list[str] = Field(default_factory=list)
    categorical_vars: list[str] = Field(default_factory=list)
    positive_label: str | None = None
    reference_label: str | None = None
    reference_levels: dict[str, str] = Field(default_factory=dict)
    scale_overrides: dict[str, Literal["continuous", "nominal", "ordinal"]] = Field(
        default_factory=dict
    )
    alpha: float = Field(default=0.05, ge=0.0001, le=0.20)
    ci_level: float | None = Field(default=None, ge=0.50, le=0.9999)
    alternative: Literal["two-sided", "less", "greater"] = "two-sided"
    review_reason: str = ""
    cross_validate_r: bool = True
    generate_figure: bool = True


class LLMSettingsUpdateRequest(BaseModel):
    mode: Literal["offline", "ollama", "openai"] = "offline"
    api_base_url: str = "http://127.0.0.1:11434/v1"
    api_key: str | None = None
    model_name: str = "qwen2.5:7b"
    timeout_seconds: float = Field(default=35.0, gt=0.0, le=120.0)
