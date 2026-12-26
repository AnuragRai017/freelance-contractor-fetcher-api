"""Jobicy public remote jobs JSON API adapter (no login required)."""

from __future__ import annotations

from typing import Optional

import httpx

from app.models import ContractRoleDTO
from app.sources.base import BaseSource, detect_engagement_type, strip_html


class JobicySource(BaseSource):
    name = "jobicy"
    display_name = "Jobicy"
    mode = "public_api"
    auth_required = False
    base_url = "https://jobicy.com/api/v2/remote-jobs"
    description = "Public remote jobs JSON API supporting count and job-type filtering."

    async def fetch(
        self,
        client: httpx.AsyncClient,
        limit: int = 50,
    ) -> tuple[list[ContractRoleDTO], int, Optional[str]]:
        resp = await client.get(self.base_url, params={"count": 50})
        resp.raise_for_status()
        payload = resp.json()
        jobs = payload.get("jobs", []) if isinstance(payload, dict) else []

        matched: list[ContractRoleDTO] = []
        for item in jobs:
            title = str(item.get("jobTitle") or "").strip()
            job_types = item.get("jobType") or []
            if isinstance(job_types, str):
                job_types = [job_types]
            description = strip_html(item.get("jobDescription") or item.get("jobExcerpt") or "")
            haystack = f"{title} {' '.join(str(t) for t in job_types)} {description}"

            engagement = detect_engagement_type(haystack)
            if not engagement:
                continue

            url = str(item.get("url") or "").strip()
            if not url:
                continue

            s_min = item.get("annualSalaryMin")
            s_max = item.get("annualSalaryMax")
            budget = None
            if s_min and s_max:
                budget = f"{s_min} - {s_max}"
            elif s_min:
                budget = f"From {s_min}"

            industry = item.get("jobIndustry") or []
            if isinstance(industry, str):
                industry = [industry]

            matched.append(
                ContractRoleDTO(
                    external_id=str(item.get("id") or url),
                    source=self.name,
                    title=title,
                    company=str(item.get("companyName") or "Unknown"),
                    location=str(item.get("jobGeo") or "Remote"),
                    is_remote=True,
                    engagement_type=engagement,
                    budget_or_salary=budget,
                    currency=str(item.get("salaryCurrency")) if item.get("salaryCurrency") else None,
                    description=description,
                    skills=[str(x) for x in industry][:10],
                    url=url,
                    posted_at=str(item.get("pubDate")) if item.get("pubDate") else None,
                    raw_metadata={"jobType": job_types, "jobLevel": item.get("jobLevel")},
                )
            )
            if len(matched) >= limit:
                break

        return matched, len(jobs), None
