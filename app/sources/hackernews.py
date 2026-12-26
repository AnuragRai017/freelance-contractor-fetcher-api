"""Hacker News Algolia public API adapter for freelance/contractor posts (no login)."""

from __future__ import annotations

from typing import Optional

import httpx

from app.models import ContractRoleDTO
from app.sources.base import BaseSource, strip_html


class HackerNewsSource(BaseSource):
    name = "hackernews"
    display_name = "Hacker News (Freelancer & Hiring)"
    mode = "public_api"
    auth_required = False
    base_url = "https://hn.algolia.com/api/v1/search_by_date"
    description = "Public Algolia HN API scanning recent 'Seeking freelancer' and contract hiring posts."

    async def fetch(
        self,
        client: httpx.AsyncClient,
        limit: int = 50,
    ) -> tuple[list[ContractRoleDTO], int, Optional[str]]:
        resp = await client.get(
            self.base_url,
            params={
                "query": "freelance OR contractor remote",
                "tags": "comment",
                "hitsPerPage": 60,
            },
        )
        resp.raise_for_status()
        payload = resp.json()
        hits = payload.get("hits", []) if isinstance(payload, dict) else []

        matched: list[ContractRoleDTO] = []
        for item in hits:
            comment_text = item.get("comment_text") or ""
            story_title = str(item.get("story_title") or "")
            story_lower = story_title.lower()

            # Focus on hiring / freelancer threads rather than general discussions
            if not any(
                marker in story_lower
                for marker in ("who is hiring", "seeking freelancer", "freelancer?", "hiring")
            ):
                continue

            cleaned = strip_html(comment_text, max_length=2000)
            if len(cleaned) < 40:
                continue

            lower = cleaned.lower()
            if not any(kw in lower for kw in ("contract", "freelance", "consultant", "hourly", "b2b")):
                continue

            # Heuristic: first line before '|' is often company/role
            first_segment = cleaned.split("|")[0].strip()[:120]
            object_id = str(item.get("objectID") or "")
            if not object_id:
                continue

            url = f"https://news.ycombinator.com/item?id={object_id}"
            engagement = "freelance" if "freelanc" in lower else "contract"

            matched.append(
                ContractRoleDTO(
                    external_id=object_id,
                    source=self.name,
                    title=f"HN: {first_segment}",
                    company=first_segment[:60],
                    location="Remote" if "remote" in lower else "See post",
                    is_remote="remote" in lower,
                    engagement_type=engagement,
                    description=cleaned,
                    skills=[],
                    url=url,
                    posted_at=str(item.get("created_at")) if item.get("created_at") else None,
                    raw_metadata={"story_title": story_title, "author": item.get("author")},
                )
            )
            if len(matched) >= limit:
                break

        return matched, len(hits), None
