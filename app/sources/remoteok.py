"""RemoteOK public JSON API adapter (no login required)."""

from __future__ import annotations

from typing import Optional

import httpx

from app.models import ContractRoleDTO
from app.sources.base import BaseSource, detect_engagement_type, strip_html


class RemoteOKSource(BaseSource):
    name = "remoteok"
    display_name = "RemoteOK"
    mode = "public_api"
    auth_required = False
    base_url = "https://remoteok.com/api"
    description = "Public JSON feed of remote tech and contract/freelance jobs."

    async def fetch(
        self,
        client: httpx.AsyncClient,
        limit: int = 50,
    ) -> tuple[list[ContractRoleDTO], int, Optional[str]]:
        resp = await client.get(self.base_url)
        resp.raise_for_status()
        payload = resp.json()

        # First entry in RemoteOK response is legal metadata dict
        jobs = [item for item in payload if isinstance(item, dict) and item.get("position")]
        matched: list[ContractRoleDTO] = []

        for item in jobs:
            title = str(item.get("position", "")).strip()
            tags = [str(t) for t in item.get("tags", []) if t]
            description = strip_html(item.get("description", ""))
            haystack = f"{title} {' '.join(tags)} {description}"
            engagement = detect_engagement_type(haystack)
            if not engagement:
                continue

            salary_min = item.get("salary_min")
            salary_max = item.get("salary_max")
            budget = None
            if salary_min and salary_max:
                budget = f"{salary_min} - {salary_max}"
            elif salary_min:
                budget = f"From {salary_min}"
            elif salary_max:
                budget = f"Up to {salary_max}"

            url = str(item.get("url") or item.get("apply_url") or "").strip()
            if not url:
                continue

            matched.append(
                ContractRoleDTO(
                    external_id=str(item.get("id") or url),
                    source=self.name,
                    title=title,
                    company=str(item.get("company") or "Unknown"),
                    location=str(item.get("location") or "Remote"),
                    is_remote=True,
                    engagement_type=engagement,
                    budget_or_salary=budget,
                    currency="USD" if budget else None,
                    description=description,
                    skills=tags[:15],
                    url=url,
                    posted_at=str(item.get("date")) if item.get("date") else None,
                    raw_metadata={"slug": item.get("slug")},
                )
            )
            if len(matched) >= limit:
                break

        return matched, len(jobs), None
