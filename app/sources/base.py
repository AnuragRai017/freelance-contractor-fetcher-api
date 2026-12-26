"""Base interface and shared contract/freelance helpers for source adapters."""

from __future__ import annotations

import html
import re
from abc import ABC, abstractmethod
from typing import Optional

import httpx

from app.models import ContractRoleDTO, SourceInfo

CONTRACT_KEYWORDS = (
    "contract",
    "contractor",
    "freelance",
    "freelancer",
    "consultant",
    "consulting",
    "gig",
    "project-based",
    "project based",
    "1099",
    "b2b",
    "hourly",
    "short-term",
    "short term",
    "part-time",
    "part time",
    "temporary",
    "temp ",
    "c2c",
)

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def strip_html(text: Optional[str], max_length: int = 2000) -> str:
    if not text:
        return ""
    unescaped = html.unescape(text)
    cleaned = _TAG_RE.sub(" ", unescaped)
    cleaned = _WS_RE.sub(" ", cleaned).strip()
    return cleaned[:max_length]


def detect_engagement_type(text: str) -> Optional[str]:
    """Return normalized engagement type if text indicates contract/freelance work."""
    lower = text.lower()
    if "freelanc" in lower or "gig" in lower:
        return "freelance"
    if "part-time" in lower or "part time" in lower:
        return "part-time-contract"
    if any(kw in lower for kw in CONTRACT_KEYWORDS):
        return "contract"
    return None


class BaseSource(ABC):
    """Abstract base class for a no-login freelance/contractor job source."""

    name: str
    display_name: str
    mode: str = "public_api"  # public_api | public_rss | gated_no_login_adapter
    auth_required: bool = False
    base_url: str = ""
    description: str = ""

    def info(self, enabled: bool) -> SourceInfo:
        return SourceInfo(
            name=self.name,
            display_name=self.display_name,
            mode=self.mode,
            auth_required=self.auth_required,
            enabled=enabled,
            base_url=self.base_url,
            description=self.description,
        )

    @abstractmethod
    async def fetch(
        self,
        client: httpx.AsyncClient,
        limit: int = 50,
    ) -> tuple[list[ContractRoleDTO], int, Optional[str]]:
        """Fetch contract/freelance roles without login.

        Returns:
            (matched_roles, raw_fetched_count, optional_note)
        """
