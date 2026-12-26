"""Arbeitnow public job board JSON API adapter (no login required)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

import httpx

from app.models import ContractRoleDTO
from app.sources.base import BaseSource, detect_engagement_type, strip_html


class ArbeitnowSource(BaseSource):
    name = "arbeitnow"
    display_name = "Arbeitnow"
    mode = "public_api"
    auth_required = False
    base_url = "https://www.arbeitnow.com/api/job-board-api"
    description = "Public job board JSON API covering Europe/global remote and contract listings."

    async def fetch(
        self,
        client: httpx.AsyncClient,
        limit: int = 50,
    ) -> tuple[list[ContractRoleDTO], int, Optional[str]]:
        resp = await client.get(self.base_url)
        resp.raise_for_status()
        payload = resp.json()
        jobs = payload.get("data", []) if isinstance(payload, dict) else []

        matched: list[ContractRoleDTO] = []
        for item in jobs:
            title = str(item.get("title") or "").strip()
            tags = [str(t) for t in item.get("tags", []) if t]
            job_types = [str(t) for t in item.get("job_types", []) if t]
            description = strip_html(item.get("description", ""))
            haystack = f"{title} {' '.join(tags)} {' '.join(job_types)} {description}"

            engagement = detect_engagement_type(haystack)
            if not engagement:
                continue

            url = str(item.get("url") or "").strip()
            if not url:
                continue

            created_at = item.get("created_at")
            posted_at = None
            if isinstance(created_at, (int, float)):
                posted_at = datetime.fromtimestamp(created_at, tz=timezone.utc).isoformat()

            matched.append(
                ContractRoleDTO(
                    external_id=str(item.get("slug") or url),
                    source=self.name,
                    title=title,
                    company=str(item.get("company_name") or "Unknown"),
                    location=str(item.get("location") or "Remote"),
                    is_remote=bool(item.get("remote", False)),
                    engagement_type=engagement,
                    description=description,
                    skills=tags[:15],
                    url=url,
                    posted_at=posted_at,
                    raw_metadata={"job_types": job_types},
                )
            )
            if len(matched) >= limit:
                break

        return matched, len(jobs), None
