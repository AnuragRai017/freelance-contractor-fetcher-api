"""Batch fetching orchestration service."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Optional

import httpx

from app.config import Settings
from app.database import Database
from app.models import BatchRunResponse, ContractRoleDTO, SourceFetchResult, SourceInfo
from app.sources import build_source_registry
from app.sources.base import BaseSource

logger = logging.getLogger(__name__)


class FetcherService:
    def __init__(self, db: Database, settings: Settings, sources: Optional[dict[str, BaseSource]] = None) -> None:
        self.db = db
        self.settings = settings
        self.sources = sources if sources is not None else build_source_registry()
        self._lock = asyncio.Lock()

    def list_sources(self) -> list[SourceInfo]:
        enabled = self.settings.parsed_enabled_sources()
        return [
            source.info(enabled=source.name in enabled)
            for source in self.sources.values()
        ]

    async def run_batch(
        self,
        trigger: str = "manual",
        batch_size: Optional[int] = None,
        source_filter: Optional[list[str]] = None,
    ) -> BatchRunResponse:
        """Fetch contract/freelance roles across enabled sources up to batch_size (default 50)."""
        target = batch_size if batch_size is not None else self.settings.batch_size
        target = max(1, min(target, 500))

        async with self._lock:
            batch_id = self.db.create_batch(trigger=trigger, batch_size_target=target)
            enabled = self.settings.parsed_enabled_sources()
            if source_filter:
                requested = {s.strip().lower() for s in source_filter if s.strip()}
                selected = [
                    s for name, s in self.sources.items() if name in requested
                ]
            else:
                selected = [
                    s for name, s in self.sources.items() if name in enabled
                ]

            headers = {
                "User-Agent": self.settings.user_agent,
                "Accept": "application/json, application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
            }
            timeout = httpx.Timeout(self.settings.request_timeout_seconds)

            source_results: list[SourceFetchResult] = []
            role_buckets: list[list[ContractRoleDTO]] = []

            async with httpx.AsyncClient(
                headers=headers,
                timeout=timeout,
                follow_redirects=True,
            ) as client:
                tasks = [
                    self._fetch_one(source, client, limit=target)
                    for source in selected
                ]
                gathered = await asyncio.gather(*tasks)

            total_candidates = 0
            for result, roles in gathered:
                source_results.append(result)
                total_candidates += len(roles)
                if roles:
                    role_buckets.append(roles)

            # Round-robin interleave so every healthy source gets represented in the 50-role batch
            interleaved = self._round_robin(role_buckets)

            new_saved = 0
            duplicates = 0
            for role in interleaved:
                if new_saved >= target:
                    break
                if self.db.insert_role_if_new(role, batch_id=batch_id):
                    new_saved += 1
                else:
                    duplicates += 1

            ok_count = sum(1 for r in source_results if r.status == "ok")
            error_count = sum(1 for r in source_results if r.status == "error")

            if ok_count > 0 and error_count == 0:
                status = "completed"
            elif ok_count > 0 and error_count > 0:
                status = "partial"
            elif error_count > 0:
                status = "failed"
            else:
                status = "completed"

            batch = self.db.finish_batch(
                batch_id=batch_id,
                total_fetched_candidates=total_candidates,
                new_roles_saved=new_saved,
                duplicates_skipped=duplicates,
                status=status,
                source_results=source_results,
            )
            logger.info(
                "Batch #%s (%s) finished with status=%s, saved=%s/%s, duplicates=%s",
                batch.id,
                trigger,
                batch.status,
                batch.new_roles_saved,
                batch.batch_size_target,
                batch.duplicates_skipped,
            )
            return batch

    async def _fetch_one(
        self,
        source: BaseSource,
        client: httpx.AsyncClient,
        limit: int,
    ) -> tuple[SourceFetchResult, list[ContractRoleDTO]]:
        start = time.monotonic()
        if source.mode == "gated_no_login_adapter":
            _, _, note = await source.fetch(client, limit=limit)
            return (
                SourceFetchResult(
                    source=source.name,
                    status="gated",
                    fetched_count=0,
                    matched_contract_count=0,
                    duration_ms=int((time.monotonic() - start) * 1000),
                    note=note,
                ),
                [],
            )

        try:
            roles, raw_count, note = await source.fetch(client, limit=limit)
            duration_ms = int((time.monotonic() - start) * 1000)
            return (
                SourceFetchResult(
                    source=source.name,
                    status="ok",
                    fetched_count=raw_count,
                    matched_contract_count=len(roles),
                    duration_ms=duration_ms,
                    note=note,
                ),
                roles,
            )
        except Exception as exc:
            duration_ms = int((time.monotonic() - start) * 1000)
            logger.warning("Source %s failed: %s", source.name, exc)
            return (
                SourceFetchResult(
                    source=source.name,
                    status="error",
                    fetched_count=0,
                    matched_contract_count=0,
                    error=f"{type(exc).__name__}: {exc}",
                    duration_ms=duration_ms,
                ),
                [],
            )

    @staticmethod
    def _round_robin(buckets: list[list[ContractRoleDTO]]) -> list[ContractRoleDTO]:
        result: list[ContractRoleDTO] = []
        max_len = max((len(b) for b in buckets), default=0)
        for idx in range(max_len):
            for bucket in buckets:
                if idx < len(bucket):
                    result.append(bucket[idx])
        return result
