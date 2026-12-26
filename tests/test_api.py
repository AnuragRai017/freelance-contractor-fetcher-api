"""Tests for Freelance Contractor Fetcher API."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.database import Database
from app.main import create_app
from app.models import ContractRoleDTO
from app.scheduler import BatchScheduler
from app.service import FetcherService
from app.sources.base import BaseSource, detect_engagement_type
from app.sources.gated_sources import FiverrPublicSource, LinkedInPublicSource, UpworkPublicSource


class FakeSource(BaseSource):
    def __init__(self, name: str, count: int) -> None:
        self.name = name
        self.display_name = f"Fake {name}"
        self.mode = "public_api"
        self.auth_required = False
        self.base_url = f"https://example.com/{name}"
        self.description = "Fake source for testing."
        self.count = count

    async def fetch(
        self,
        client: httpx.AsyncClient,
        limit: int = 50,
    ) -> tuple[list[ContractRoleDTO], int, Optional[str]]:
        roles = [
            ContractRoleDTO(
                external_id=f"{self.name}-{i}",
                source=self.name,
                title=f"Contract Python Engineer #{i}",
                company=f"Company {self.name} {i}",
                location="Remote",
                is_remote=True,
                engagement_type="freelance" if i % 2 == 0 else "contract",
                budget_or_salary="$80-$120/hr",
                currency="USD",
                description="Remote freelance contract role building FastAPI services.",
                skills=["python", "fastapi"],
                url=f"https://example.com/{self.name}/jobs/{i}",
            )
            for i in range(min(self.count, limit))
        ]
        return roles, self.count, None


class FailingSource(BaseSource):
    name = "broken"
    display_name = "Broken Source"
    mode = "public_api"
    base_url = "https://example.com/broken"
    description = "Always fails."

    async def fetch(self, client: httpx.AsyncClient, limit: int = 50):
        raise RuntimeError("upstream timeout")


def test_default_settings_batch_50_and_3x_daily() -> None:
    s = Settings()
    assert s.batch_size == 50
    times = s.parsed_schedule_times()
    assert len(times) == 3
    assert times == [(8, 0), (14, 0), (20, 0)]


def test_detect_engagement_type() -> None:
    assert detect_engagement_type("Senior Freelance Designer") == "freelance"
    assert detect_engagement_type("6-month B2B Contract Engineer") == "contract"
    assert detect_engagement_type("Part-time Python Developer") == "part-time-contract"
    assert detect_engagement_type("Full-time Staff Accountant") is None


@pytest.mark.asyncio
async def test_batch_caps_at_50_interleaves_and_deduplicates(tmp_path: Path) -> None:
    db = Database(str(tmp_path / "test.db"))
    cfg = Settings(
        database_path=str(tmp_path / "test.db"),
        batch_size=50,
        enabled_sources="alpha,beta,linkedin_public,fiverr_public,upwork_public",
    )
    sources = {
        "alpha": FakeSource("alpha", 40),
        "beta": FakeSource("beta", 40),
        "linkedin_public": LinkedInPublicSource(),
        "fiverr_public": FiverrPublicSource(),
        "upwork_public": UpworkPublicSource(),
    }
    service = FetcherService(db=db, settings=cfg, sources=sources)

    first = await service.run_batch(trigger="scheduled")
    assert first.status == "completed"
    assert first.batch_size_target == 50
    assert first.new_roles_saved == 50
    assert first.duplicates_skipped == 0

    statuses = {r.source: r.status for r in first.source_results}
    assert statuses["alpha"] == "ok"
    assert statuses["beta"] == "ok"
    assert statuses["linkedin_public"] == "gated"
    assert statuses["fiverr_public"] == "gated"
    assert statuses["upwork_public"] == "gated"

    # Both alpha and beta should be represented evenly (25 each) via round-robin
    stats = db.get_stats()
    assert stats["total_roles"] == 50
    assert stats["by_source"]["alpha"] == 25
    assert stats["by_source"]["beta"] == 25

    # Second run skips the 50 already saved roles and inserts the remaining 30 unique roles
    second = await service.run_batch(trigger="scheduled")
    assert second.new_roles_saved == 30
    assert second.duplicates_skipped == 50
    assert db.get_stats()["total_roles"] == 80


@pytest.mark.asyncio
async def test_partial_status_when_one_source_fails(tmp_path: Path) -> None:
    db = Database(str(tmp_path / "partial.db"))
    cfg = Settings(
        database_path=str(tmp_path / "partial.db"),
        batch_size=50,
        enabled_sources="alpha,broken",
    )
    sources = {"alpha": FakeSource("alpha", 10), "broken": FailingSource()}
    service = FetcherService(db=db, settings=cfg, sources=sources)

    batch = await service.run_batch(trigger="manual")
    assert batch.status == "partial"
    assert batch.new_roles_saved == 10


def test_api_endpoints_and_scheduler(tmp_path: Path) -> None:
    db_file = str(tmp_path / "api.db")
    db = Database(db_file)
    cfg = Settings(
        database_path=db_file,
        batch_size=50,
        enabled_sources="alpha,beta",
    )
    sources = {"alpha": FakeSource("alpha", 30), "beta": FakeSource("beta", 30)}
    service = FetcherService(db=db, settings=cfg, sources=sources)

    app = create_app(db_path=db_file, enable_scheduler=True, service_override=service)
    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        body = health.json()
        assert body["scheduler"]["batch_size"] == 50
        assert len(body["scheduler"]["daily_times"]) == 3
        assert len(body["scheduler"]["next_run_times"]) == 3

        sources_resp = client.get("/sources")
        assert sources_resp.status_code == 200
        assert len(sources_resp.json()) == 2

        run_resp = client.post("/batches/run")
        assert run_resp.status_code == 200
        run_data = run_resp.json()
        assert run_data["new_roles_saved"] == 50

        roles_resp = client.get("/roles", params={"limit": 10, "engagement_type": "freelance"})
        assert roles_resp.status_code == 200
        roles_data = roles_resp.json()
        assert roles_data["total"] == 26
        assert len(roles_data["items"]) == 10

        first_id = roles_data["items"][0]["id"]
        detail_resp = client.get(f"/roles/{first_id}")
        assert detail_resp.status_code == 200
        assert detail_resp.json()["id"] == first_id

        not_found = client.get("/roles/999999")
        assert not_found.status_code == 404

        batches_resp = client.get("/batches")
        assert batches_resp.status_code == 200
        assert len(batches_resp.json()) == 1

        stats_resp = client.get("/stats")
        assert stats_resp.status_code == 200
        assert stats_resp.json()["total_roles"] == 50


@pytest.mark.asyncio
async def test_fetch_to_json_persists_and_deduplicates_across_runs(tmp_path: Path) -> None:
    import json
    from scripts.fetch_to_json import fetch_and_export

    data_dir = tmp_path / "data"
    cfg = Settings(
        database_path=str(tmp_path / "unused.db"),
        batch_size=50,
        enabled_sources="alpha,beta",
    )
    dummy_db = Database(str(tmp_path / "dummy.db"))
    service = FetcherService(
        db=dummy_db,
        settings=cfg,
        sources={"alpha": FakeSource("alpha", 40), "beta": FakeSource("beta", 40)},
    )

    first_batch, first_roles = await fetch_and_export(
        data_dir=data_dir,
        settings=cfg,
        service_override=service,
        trigger="scheduled",
    )
    assert first_batch.new_roles_saved == 50
    assert len(first_roles) == 50

    roles_doc = json.loads((data_dir / "roles.json").read_text(encoding="utf-8"))
    latest_doc = json.loads((data_dir / "latest_batch.json").read_text(encoding="utf-8"))
    batches_doc = json.loads((data_dir / "batches.json").read_text(encoding="utf-8"))

    assert roles_doc["total_roles"] == 50
    assert len(roles_doc["roles"]) == 50
    assert latest_doc["new_roles_count"] == 50
    assert latest_doc["batch"]["run_number"] == 1
    assert batches_doc["total_batches"] == 1

    # Second run loads existing roles.json and deduplicates across stateless runs
    second_batch, second_roles = await fetch_and_export(
        data_dir=data_dir,
        settings=cfg,
        service_override=service,
        trigger="scheduled",
    )
    assert second_batch.new_roles_saved == 30
    assert second_batch.duplicates_skipped == 50
    assert len(second_roles) == 30

    roles_doc2 = json.loads((data_dir / "roles.json").read_text(encoding="utf-8"))
    latest_doc2 = json.loads((data_dir / "latest_batch.json").read_text(encoding="utf-8"))
    batches_doc2 = json.loads((data_dir / "batches.json").read_text(encoding="utf-8"))

    assert roles_doc2["total_roles"] == 80
    assert len(roles_doc2["roles"]) == 80
    assert latest_doc2["new_roles_count"] == 30
    assert latest_doc2["batch"]["run_number"] == 2
    assert batches_doc2["total_batches"] == 2

