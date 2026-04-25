from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


class JobStage(str, Enum):
    DISCOVERED = "discovered"
    ENRICHED = "enriched"
    SCORED = "scored"
    TAILORED = "tailored"
    APPLIED = "applied"
    FAILED = "failed"


class RunStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class SetupProfileRequest(BaseModel):
    full_name: str = Field(..., min_length=2)
    headline: Optional[str] = None
    resume_text: str = Field(..., min_length=40)
    preferred_roles: list[str] = Field(default_factory=list)
    preferred_locations: list[str] = Field(default_factory=list)
    remote_only: bool = True
    min_salary: Optional[int] = None


class CredentialUpsertRequest(BaseModel):
    provider: str = Field(..., min_length=2)
    api_key: str = Field(..., min_length=8)
    label: Optional[str] = None


class CredentialResponse(BaseModel):
    id: str
    provider: str
    label: Optional[str] = None
    masked_key: str
    created_at: datetime
    updated_at: datetime


class PipelineRunRequest(BaseModel):
    stages: list[str] = Field(default_factory=lambda: ["discover", "enrich", "score", "tailor", "apply"])
    min_score: int = Field(default=7, ge=1, le=10)
    dry_run: bool = False


class PipelineRunResponse(BaseModel):
    run_id: str
    status: RunStatus
    message: str


class JobRecord(BaseModel):
    id: str = Field(alias="_id")
    user_id: str
    title: str
    company: Optional[str] = None
    source: Optional[str] = None
    source_url: str
    stage: JobStage
    fit_score: Optional[int] = None
    stage_details: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime

    class Config:
        populate_by_name = True


class PipelineRetryRequest(BaseModel):
    run_id: str


class PipelineResetFailedResponse(BaseModel):
    reset_count: int

