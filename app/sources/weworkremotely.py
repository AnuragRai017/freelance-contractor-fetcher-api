"""We Work Remotely public RSS feed adapter (no login required)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Optional

import httpx

from app.models import ContractRoleDTO
from app.sources.base import BaseSource, detect_engagement_type, strip_html


class WeWorkRemotelySource(BaseSource):
    name = "weworkremotely"
    display_name = "We Work Remotely"
    mode = "public_rss"
    auth_required = False
    base_url = "https://weworkremotely.com/remote-jobs.rss"
    description = "Public RSS feed of remote roles filtered for contract and freelance work."

    async def fetch(
        self,
        client: httpx.AsyncClient,
        limit: int = 50,
    ) -> tuple[list[ContractRoleDTO], int, Optional[str]]:
        resp = await client.get(self.base_url)
        resp.raise_for_status()

        root = ET.fromstring(resp.text)
        items = root.findall(".//channel/item")
        matched: list[ContractRoleDTO] = []

        for item in items:
            raw_title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            guid = (item.findtext("guid") or link).strip()
            pub_date = (item.findtext("pubDate") or "").strip() or None
            region = (item.findtext("region") or "Remote").strip()
            category = (item.findtext("category") or "").strip()
            raw_type = (item.findtext("type") or "").strip()
            description = strip_html(item.findtext("description") or "")

            if not raw_title or not link:
                continue

            if ":" in raw_title:
                company, title = [part.strip() for part in raw_title.split(":", 1)]
            else:
                company, title = "Unknown", raw_title

            haystack = f"{title} {raw_type} {category} {description}"
            engagement = detect_engagement_type(haystack)
            if not engagement:
                continue

            matched.append(
                ContractRoleDTO(
                    external_id=guid,
                    source=self.name,
                    title=title,
                    company=company or "Unknown",
                    location=region or "Remote",
                    is_remote=True,
                    engagement_type=engagement,
                    description=description,
                    skills=[category] if category else [],
                    url=link,
                    posted_at=pub_date,
                    raw_metadata={"type": raw_type, "category": category},
                )
            )
            if len(matched) >= limit:
                break

        return matched, len(items), None
