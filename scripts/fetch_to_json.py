"""Fetch a batch of freelance/contractor roles and persist them as JSON files for Git storage.

Designed for stateless CI/CD runs (e.g. GitHub Actions):
1. Loads existing roles from ``data/roles.json`` into a temporary SQLite DB for deduplication.
2. Runs ``FetcherService.run_batch`` across enabled no-login public sources (default: 50 roles).
3. Exports updated JSON files back into ``data/``:
   - ``data/roles.json``: full deduplicated catalog of fetched roles (newest first)
   - ``data/latest_batch.json``: latest batch metadata + newly added roles from that batch
   - ``data/batches.json``: batch run history and per-source diagnostics (newest first)
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

# Ensure repository root is importable when executed as `python scripts/fetch_to_json.py`
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.config import Settings
from app.database import Database, make_dedup_hash
from app.models import BatchRunResponse, ContractRoleDTO
from app.service import FetcherService

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("fetch_to_json")

MAX_BATCH_HISTORY = 500


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("Could not parse %s (%s); starting fresh.", path, exc)
        return default


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _seed_existing_roles(db: Database, existing_roles: list[dict[str, Any]]) -> None:
    """Load previously saved JSON roles into SQLite so deduplication works across CI runs."""
    if not existing_roles:
        return

    with db.connect() as conn:
        for item in existing_roles:
            try:
                dto = ContractRoleDTO(
                    external_id=str(item["external_id"]),
                    source=str(item["source"]),
                    title=str(item["title"]),
                    company=str(item.get("company") or "Unknown"),
                    location=str(item.get("location") or "Remote"),
                    is_remote=bool(item.get("is_remote", True)),
                    engagement_type=str(item.get("engagement_type") or "contract"),
                    budget_or_salary=item.get("budget_or_salary"),
                    currency=item.get("currency"),
                    description=str(item.get("description") or ""),
                    skills=list(item.get("skills") or []),
                    url=str(item["url"]),
                    posted_at=item.get("posted_at"),
                    raw_metadata=dict(item.get("raw_metadata") or {}),
                )
            except Exception as exc:
                logger.warning("Skipping malformed existing role entry: %s", exc)
                continue

            conn.execute(
                """
                INSERT OR IGNORE INTO roles (
                    batch_id, external_id, source, dedup_hash, title, company,
                    location, is_remote, engagement_type, budget_or_salary,
                    currency, description, skills_json, url, posted_at,
                    raw_metadata_json, fetched_at
                ) VALUES (NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    dto.external_id,
                    dto.source,
                    make_dedup_hash(dto),
                    dto.title,
                    dto.company,
                    dto.location,
                    1 if dto.is_remote else 0,
                    dto.engagement_type,
                    dto.budget_or_salary,
                    dto.currency,
                    dto.description,
                    json.dumps(dto.skills),
                    dto.url,
                    dto.posted_at,
                    json.dumps(dto.raw_metadata),
                    str(item.get("fetched_at") or datetime.now(timezone.utc).isoformat()),
                ),
            )


async def fetch_and_export(
    data_dir: Path,
    settings: Optional[Settings] = None,
    service_override: Optional[FetcherService] = None,
    batch_size: Optional[int] = None,
    trigger: str = "github_actions",
    source_filter: Optional[list[str]] = None,
) -> tuple[BatchRunResponse, list[dict[str, Any]]]:
    """Run one fetch batch and update JSON files under ``data_dir``."""
    cfg = settings or Settings()
    target_size = batch_size if batch_size is not None else cfg.batch_size

    roles_path = data_dir / "roles.json"
    batches_path = data_dir / "batches.json"
    latest_batch_path = data_dir / "latest_batch.json"

    existing_roles_doc = _read_json(roles_path, {"roles": []})
    existing_roles: list[dict[str, Any]] = list(existing_roles_doc.get("roles") or [])

    existing_batches_doc = _read_json(batches_path, {"batches": []})
    existing_batches: list[dict[str, Any]] = list(existing_batches_doc.get("batches") or [])

    with tempfile.TemporaryDirectory(prefix="freelance_fetch_") as tmp_dir:
        tmp_db_path = str(Path(tmp_dir) / "fetch.db")
        db = Database(tmp_db_path)
        _seed_existing_roles(db, existing_roles)

        if service_override is not None:
            # Allow tests to inject fake sources while still using the seeded temp DB
            service = FetcherService(
                db=db,
                settings=service_override.settings,
                sources=service_override.sources,
            )
        else:
            service = FetcherService(db=db, settings=cfg)

        batch = await service.run_batch(
            trigger=trigger,
            batch_size=target_size,
            source_filter=source_filter,
        )

        _, new_role_models = db.list_roles(limit=max(target_size, 500), offset=0, batch_id=batch.id)
        new_roles = [role.model_dump(exclude={"id", "batch_id"}) for role in new_role_models]

    # Assign monotonic run id independent of temporary SQLite row id
    next_run_number = max((int(b.get("run_number", 0)) for b in existing_batches), default=0) + 1
    batch_record = batch.model_dump(exclude={"id"})
    batch_record["run_number"] = next_run_number

    updated_at = datetime.now(timezone.utc).isoformat()
    merged_roles = new_roles + existing_roles
    updated_batches = ([batch_record] + existing_batches)[:MAX_BATCH_HISTORY]

    _write_json(
        roles_path,
        {
            "updated_at": updated_at,
            "total_roles": len(merged_roles),
            "roles": merged_roles,
        },
    )
    _write_json(
        latest_batch_path,
        {
            "batch": batch_record,
            "new_roles_count": len(new_roles),
            "roles": new_roles,
        },
    )
    _write_json(
        batches_path,
        {
            "updated_at": updated_at,
            "total_batches": len(updated_batches),
            "batches": updated_batches,
        },
    )

    logger.info(
        "Exported JSON to %s: +%d new roles (total=%d), status=%s",
        data_dir,
        len(new_roles),
        len(merged_roles),
        batch.status,
    )
    return batch, new_roles


def main() -> int:
    data_dir = Path(os.getenv("DATA_DIR", str(REPO_ROOT / "data")))
    raw_batch_size = os.getenv("BATCH_SIZE", "").strip()
    if raw_batch_size:
        batch_size: Optional[int] = int(raw_batch_size)
    else:
        os.environ.pop("BATCH_SIZE", None)
        batch_size = None
    trigger = os.getenv("FETCH_TRIGGER", "github_actions")
    raw_sources = os.getenv("SOURCE_FILTER", "").strip()
    source_filter = [s.strip() for s in raw_sources.split(",") if s.strip()] or None

    batch, _ = asyncio.run(
        fetch_and_export(
            data_dir=data_dir,
            batch_size=batch_size,
            trigger=trigger,
            source_filter=source_filter,
        )
    )
    return 0 if batch.status in {"completed", "partial"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
