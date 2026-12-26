"""Pydantic schemas for roles, batch runs, source statuses, and API responses."""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class ContractRoleDTO(BaseModel):
    """Normalized freelance/contractor role returned by a source adapter."""

    external_id: str
    source: str
    title: str
    company: str = "Unknown"
    location: str = "Remote"
    is_remote: bool = True
    engagement_type: str = "contract"  # contract | freelance | part-time-contract | gig
    budget_or_salary: Optional[str] = None
    currency: Optional[str] = None
    description: str = ""
    skills: list[str] = Field(default_factory=list)
    url: str
    posted_at: Optional[str] = None
    raw_metadata: dict[str, Any] = Field(default_factory=dict)


class ContractRoleResponse(ContractRoleDTO):
    """Persisted role with database ID and fetch metadata."""

    id: int
    batch_id: Optional[int] = None
    fetched_at: str


class RoleListResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[ContractRoleResponse]


class SourceFetchResult(BaseModel):
    source: str
    status: str  # ok | skipped | gated | error
    fetched_count: int = 0
    matched_contract_count: int = 0
    error: Optional[str] = None
    duration_ms: int = 0
    note: Optional[str] = None


class BatchRunResponse(BaseModel):
    id: int
    trigger: str  # scheduled | manual | startup
    batch_size_target: int
    total_fetched_candidates: int
    new_roles_saved: int
    duplicates_skipped: int
    status: str  # running | completed | partial | failed
    started_at: str
    finished_at: Optional[str] = None
    source_results: list[SourceFetchResult] = Field(default_factory=list)


class SourceInfo(BaseModel):
    name: str
    display_name: str
    mode: str  # public_api | public_rss | gated_no_login_adapter
    auth_required: bool = False
    enabled: bool
    base_url: str
    description: str


class ScheduleStatus(BaseModel):
    enabled: bool
    timezone: str
    daily_times: list[str]
    batch_size: int
    next_run_times: list[str] = Field(default_factory=list)


class HealthResponse(BaseModel):
    status: str
    app_name: str
    version: str
    total_roles_stored: int
    total_batches_run: int
    scheduler: ScheduleStatus
