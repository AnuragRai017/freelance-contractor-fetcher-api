"""Compliant adapter stubs for login/anti-bot-gated platforms (LinkedIn, Fiverr, Upwork).

These platforms actively restrict unauthenticated automated scraping via login walls,
rate limits, or bot checks. This API never bypasses logins, CAPTCHAs, or access controls.
Instead, these adapters report their gated status transparently and provide clean
extension points if you later supply an official API token or approved feed URL.
"""

from __future__ import annotations

from typing import Optional

import httpx

from app.models import ContractRoleDTO
from app.sources.base import BaseSource


class _GatedPlatformSource(BaseSource):
    mode = "gated_no_login_adapter"
    auth_required = False
    gated_reason: str = ""

    async def fetch(
        self,
        client: httpx.AsyncClient,
        limit: int = 50,
    ) -> tuple[list[ContractRoleDTO], int, Optional[str]]:
        return [], 0, self.gated_reason


class LinkedInPublicSource(_GatedPlatformSource):
    name = "linkedin_public"
    display_name = "LinkedIn (Public / API Connector)"
    base_url = "https://www.linkedin.com/jobs/"
    description = (
        "LinkedIn restricts unauthenticated scraping. Connect LinkedIn's official API "
        "or an authorized aggregator feed to enable ingestion."
    )
    gated_reason = (
        "Skipped: LinkedIn requires authentication or official API access; "
        "no login/anti-bot bypass is performed."
    )


class FiverrPublicSource(_GatedPlatformSource):
    name = "fiverr_public"
    display_name = "Fiverr (Public / API Connector)"
    base_url = "https://www.fiverr.com/"
    description = (
        "Fiverr has no public unauthenticated jobs JSON API and protects pages with "
        "bot verification. Add an authorized feed/partner API to enable."
    )
    gated_reason = (
        "Skipped: Fiverr gates automated unauthenticated access; "
        "no CAPTCHA/anti-bot bypass is performed."
    )


class UpworkPublicSource(_GatedPlatformSource):
    name = "upwork_public"
    display_name = "Upwork (Official API Connector)"
    base_url = "https://www.upwork.com/developer/"
    description = (
        "Upwork retired unauthenticated RSS feeds and requires OAuth API credentials "
        "for programmatic job search."
    )
    gated_reason = (
        "Skipped: Upwork requires official OAuth API access; "
        "no login/anti-bot bypass is performed."
    )
