"""FastAPI entrypoint for the Freelance Contractor Fetcher API."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, HTTPException, Query

from app.config import settings
from app.database import Database
from app.models import (
    BatchRunResponse,
    ContractRoleResponse,
    HealthResponse,
    RoleListResponse,
    ScheduleStatus,
    SourceInfo,
)
from app.scheduler import BatchScheduler
from app.service import FetcherService

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)


def create_app(
    db_path: Optional[str] = None,
    enable_scheduler: Optional[bool] = None,
    service_override: Optional[FetcherService] = None,
) -> FastAPI:
    app_settings = settings.model_copy()
    if db_path is not None:
        app_settings.database_path = db_path
    if enable_scheduler is not None:
        app_settings.scheduler_enabled = enable_scheduler

    db = Database(app_settings.database_path)
    service = service_override if service_override is not None else FetcherService(db, app_settings)
    batch_scheduler = BatchScheduler(service, app_settings)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        batch_scheduler.start()
        if app_settings.fetch_on_startup:
            stats = db.get_stats()
            if stats["total_roles"] == 0:
                await service.run_batch(trigger="startup", batch_size=app_settings.batch_size)
        try:
            yield
        finally:
            batch_scheduler.stop()

    app = FastAPI(
        title=app_settings.app_name,
        version=app_settings.app_version,
        description=(
            "Aggregates freelance and contractor roles from public, no-login APIs and RSS feeds "
            "in batches of 50 roles, running automatically 3 times a day every day."
        ),
        lifespan=lifespan,
    )

    @app.get("/health", response_model=HealthResponse, tags=["system"])
    def health() -> HealthResponse:
        stats = db.get_stats()
        return HealthResponse(
            status="ok",
            app_name=app_settings.app_name,
            version=app_settings.app_version,
            total_roles_stored=int(stats["total_roles"]),
            total_batches_run=int(stats["total_batches"]),
            scheduler=batch_scheduler.status(),
        )

    @app.get("/stats", tags=["system"])
    def stats() -> dict[str, object]:
        return {
            **db.get_stats(),
            "scheduler": batch_scheduler.status().model_dump(),
        }

    @app.get("/sources", response_model=list[SourceInfo], tags=["sources"])
    def list_sources() -> list[SourceInfo]:
        return service.list_sources()

    @app.get("/schedule", response_model=ScheduleStatus, tags=["scheduler"])
    def get_schedule() -> ScheduleStatus:
        return batch_scheduler.status()

    @app.post("/batches/run", response_model=BatchRunResponse, tags=["batches"])
    async def trigger_batch(
        batch_size: int = Query(
            default=app_settings.batch_size,
            ge=1,
            le=500,
            description="Target number of new roles to save in this batch (default: 50).",
        ),
        sources: Optional[str] = Query(
            default=None,
            description="Optional comma-separated list of source names to fetch.",
        ),
    ) -> BatchRunResponse:
        source_filter = [s.strip() for s in sources.split(",")] if sources else None
        return await service.run_batch(
            trigger="manual",
            batch_size=batch_size,
            source_filter=source_filter,
        )

    @app.get("/batches", response_model=list[BatchRunResponse], tags=["batches"])
    def list_batches(
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ) -> list[BatchRunResponse]:
        return db.list_batches(limit=limit, offset=offset)

    @app.get("/batches/{batch_id}", response_model=BatchRunResponse, tags=["batches"])
    def get_batch(batch_id: int) -> BatchRunResponse:
        batch = db.get_batch(batch_id)
        if not batch:
            raise HTTPException(status_code=404, detail=f"Batch {batch_id} not found")
        return batch

    @app.get("/roles", response_model=RoleListResponse, tags=["roles"])
    def list_roles(
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
        source: Optional[str] = Query(default=None),
        engagement_type: Optional[str] = Query(default=None),
        q: Optional[str] = Query(default=None, description="Search title, company, description, or skills"),
        remote_only: bool = Query(default=False),
        batch_id: Optional[int] = Query(default=None),
    ) -> RoleListResponse:
        total, items = db.list_roles(
            limit=limit,
            offset=offset,
            source=source,
            engagement_type=engagement_type,
            query=q,
            remote_only=remote_only,
            batch_id=batch_id,
        )
        return RoleListResponse(total=total, limit=limit, offset=offset, items=items)

    @app.get("/roles/{role_id}", response_model=ContractRoleResponse, tags=["roles"])
    def get_role(role_id: int) -> ContractRoleResponse:
        role = db.get_role(role_id)
        if not role:
            raise HTTPException(status_code=404, detail=f"Role {role_id} not found")
        return role

    return app


app = create_app()
