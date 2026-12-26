"""The Muse public jobs API adapter (no login required)."""

from __future__ import annotations

from typing import Optional

import httpx

from app.models import ContractRoleDTO
from app.sources.base import BaseSource, detect_engagement_type, strip_html


class TheMuseSource(BaseSource):
    name = "themuse"
    display_name = "The Muse"
    mode = "public_api"
    auth_required = False
    base_url = "https://www.themuse.com/api/public/jobs"
    description = "Public jobs API filtered for contract, freelance, and consulting roles."

    async def fetch(
        self,
        client: httpx.AsyncClient,
        limit: int = 50,
    ) -> tuple[list[ContractRoleDTO], int, Optional[str]]:
        resp = await client.get(self.base_url, params={"page": 1})
        resp.raise_for_status()
        payload = resp.json()
        jobs = payload.get("results", []) if isinstance(payload, dict) else []

        matched: list[ContractRoleDTO] = []
        for item in jobs:
            title = str(item.get("name") or "").strip()
            contents = strip_html(item.get("contents") or "")
            company_obj = item.get("company") or {}
            company = str(company_obj.get("name") or "Unknown")
            locations = [loc.get("name", "") for loc in item.get("locations", []) if loc.get("name")]
            location_str = ", ".join(locations) if locations else "Remote"
            categories = [cat.get("name", "") for cat in item.get("categories", []) if cat.get("name")]

            haystack = f"{title} {' '.join(categories)} {contents}"
            engagement = detect_engagement_type(haystack)
            if not engagement:
                continue

            refs = item.get("refs") or {}
            url = str(refs.get("landing_page") or "").strip()
            if not url:
                continue

            matched.append(
                ContractRoleDTO(
                    external_id=str(item.get("id") or url),
                    source=self.name,
                    title=title,
                    company=company,
                    location=location_str,
                    is_remote="remote" in location_str.lower() or "flexible" in location_str.lower(),
                    engagement_type=engagement,
                    description=contents,
                    skills=categories[:10],
                    url=url,
                    posted_at=str(item.get("publication_date")) if item.get("publication_date") else None,
                    raw_metadata={"levels": [lv.get("name") for lv in item.get("levels", [])]},
                )
            )
            if len(matched) >= limit:
                break

        return matched, len(jobs), None
