"""Remotive public JSON API adapter (no login required)."""

from __future__ import annotations

from typing import Optional

import httpx

from app.models import ContractRoleDTO
from app.sources.base import BaseSource, detect_engagement_type, strip_html


class RemotiveSource(BaseSource):
    name = "remotive"
    display_name = "Remotive"
    mode = "public_api"
    auth_required = False
    base_url = "https://remotive.com/api/remote-jobs"
    description = "Public remote jobs JSON API filtered for contract and freelance roles."

    async def fetch(
        self,
        client: httpx.AsyncClient,
        limit: int = 50,
    ) -> tuple[list[ContractRoleDTO], int, Optional[str]]:
        resp = await client.get(self.base_url, params={"limit": 100})
        resp.raise_for_status()
        payload = resp.json()
        jobs = payload.get("jobs", []) if isinstance(payload, dict) else []

        matched: list[ContractRoleDTO] = []
        for item in jobs:
            job_type = str(item.get("job_type") or "")
            title = str(item.get("title") or "").strip()
            tags = [str(t) for t in item.get("tags", []) if t]
            description = strip_html(item.get("description", ""))

            engagement = None
            if job_type.lower() in {"contract", "freelance", "part_time"}:
                engagement = "freelance" if "freelance" in job_type.lower() else (
                    "part-time-contract" if "part_time" in job_type.lower() else "contract"
                )
            else:
                engagement = detect_engagement_type(f"{title} {job_type} {' '.join(tags)} {description}")

            if not engagement:
                continue

            url = str(item.get("url") or "").strip()
            if not url:
                continue

            salary = str(item.get("salary") or "").strip() or None
            matched.append(
                ContractRoleDTO(
                    external_id=str(item.get("id") or url),
                    source=self.name,
                    title=title,
                    company=str(item.get("company_name") or "Unknown"),
                    location=str(item.get("candidate_required_location") or "Remote"),
                    is_remote=True,
                    engagement_type=engagement,
                    budget_or_salary=salary,
                    description=description,
                    skills=tags[:15],
                    url=url,
                    posted_at=str(item.get("publication_date")) if item.get("publication_date") else None,
                    raw_metadata={"category": item.get("category"), "job_type": job_type},
                )
            )
            if len(matched) >= limit:
                break

        return matched, len(jobs), None
