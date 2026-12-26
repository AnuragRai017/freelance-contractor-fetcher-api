"""Registry of all freelance/contractor source adapters."""

from __future__ import annotations

from app.sources.arbeitnow import ArbeitnowSource
from app.sources.base import BaseSource
from app.sources.gated_sources import (
    FiverrPublicSource,
    LinkedInPublicSource,
    UpworkPublicSource,
)
from app.sources.hackernews import HackerNewsSource
from app.sources.jobicy import JobicySource
from app.sources.remoteok import RemoteOKSource
from app.sources.remotive import RemotiveSource
from app.sources.themuse import TheMuseSource
from app.sources.weworkremotely import WeWorkRemotelySource


def build_source_registry() -> dict[str, BaseSource]:
    sources: list[BaseSource] = [
        RemoteOKSource(),
        RemotiveSource(),
        ArbeitnowSource(),
        JobicySource(),
        WeWorkRemotelySource(),
        HackerNewsSource(),
        TheMuseSource(),
        LinkedInPublicSource(),
        FiverrPublicSource(),
        UpworkPublicSource(),
    ]
    return {source.name: source for source in sources}
