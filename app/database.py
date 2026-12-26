"""SQLite persistence layer for freelance roles and batch run history."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional

from app.models import (
    BatchRunResponse,
    ContractRoleDTO,
    ContractRoleResponse,
    SourceFetchResult,
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def make_dedup_hash(role: ContractRoleDTO) -> str:
    """Stable hash to deduplicate identical listings across fetches/URLs."""
    key = f"{role.url.strip().lower()}|{role.title.strip().lower()}|{role.company.strip().lower()}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


class Database:
    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS batches (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    trigger TEXT NOT NULL,
                    batch_size_target INTEGER NOT NULL,
                    total_fetched_candidates INTEGER NOT NULL DEFAULT 0,
                    new_roles_saved INTEGER NOT NULL DEFAULT 0,
                    duplicates_skipped INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'running',
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    source_results_json TEXT NOT NULL DEFAULT '[]'
                );

                CREATE TABLE IF NOT EXISTS roles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    batch_id INTEGER,
                    external_id TEXT NOT NULL,
                    source TEXT NOT NULL,
                    dedup_hash TEXT NOT NULL,
                    title TEXT NOT NULL,
                    company TEXT NOT NULL,
                    location TEXT NOT NULL,
                    is_remote INTEGER NOT NULL DEFAULT 1,
                    engagement_type TEXT NOT NULL DEFAULT 'contract',
                    budget_or_salary TEXT,
                    currency TEXT,
                    description TEXT NOT NULL DEFAULT '',
                    skills_json TEXT NOT NULL DEFAULT '[]',
                    url TEXT NOT NULL,
                    posted_at TEXT,
                    raw_metadata_json TEXT NOT NULL DEFAULT '{}',
                    fetched_at TEXT NOT NULL,
                    UNIQUE(source, external_id),
                    UNIQUE(dedup_hash),
                    FOREIGN KEY(batch_id) REFERENCES batches(id)
                );

                CREATE INDEX IF NOT EXISTS idx_roles_source ON roles(source);
                CREATE INDEX IF NOT EXISTS idx_roles_fetched_at ON roles(fetched_at DESC);
                CREATE INDEX IF NOT EXISTS idx_roles_batch_id ON roles(batch_id);
                CREATE INDEX IF NOT EXISTS idx_roles_engagement ON roles(engagement_type);
                """
            )

    def create_batch(self, trigger: str, batch_size_target: int) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO batches (trigger, batch_size_target, status, started_at)
                VALUES (?, ?, 'running', ?)
                """,
                (trigger, batch_size_target, utc_now_iso()),
            )
            return int(cur.lastrowid)

    def finish_batch(
        self,
        batch_id: int,
        total_fetched_candidates: int,
        new_roles_saved: int,
        duplicates_skipped: int,
        status: str,
        source_results: list[SourceFetchResult],
    ) -> BatchRunResponse:
        finished_at = utc_now_iso()
        results_json = json.dumps([r.model_dump() for r in source_results])
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE batches
                SET total_fetched_candidates = ?,
                    new_roles_saved = ?,
                    duplicates_skipped = ?,
                    status = ?,
                    finished_at = ?,
                    source_results_json = ?
                WHERE id = ?
                """,
                (
                    total_fetched_candidates,
                    new_roles_saved,
                    duplicates_skipped,
                    status,
                    finished_at,
                    results_json,
                    batch_id,
                ),
            )
        batch = self.get_batch(batch_id)
        assert batch is not None
        return batch

    def insert_role_if_new(self, role: ContractRoleDTO, batch_id: int) -> bool:
        """Insert a role and return True if inserted, False if duplicate."""
        dedup_hash = make_dedup_hash(role)
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO roles (
                    batch_id, external_id, source, dedup_hash, title, company,
                    location, is_remote, engagement_type, budget_or_salary,
                    currency, description, skills_json, url, posted_at,
                    raw_metadata_json, fetched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    batch_id,
                    role.external_id,
                    role.source,
                    dedup_hash,
                    role.title,
                    role.company,
                    role.location,
                    1 if role.is_remote else 0,
                    role.engagement_type,
                    role.budget_or_salary,
                    role.currency,
                    role.description,
                    json.dumps(role.skills),
                    role.url,
                    role.posted_at,
                    json.dumps(role.raw_metadata),
                    utc_now_iso(),
                ),
            )
            return cur.rowcount > 0

    def list_roles(
        self,
        limit: int = 50,
        offset: int = 0,
        source: Optional[str] = None,
        engagement_type: Optional[str] = None,
        query: Optional[str] = None,
        remote_only: bool = False,
        batch_id: Optional[int] = None,
    ) -> tuple[int, list[ContractRoleResponse]]:
        clauses: list[str] = []
        params: list[object] = []

        if source:
            clauses.append("LOWER(source) = LOWER(?)")
            params.append(source)
        if engagement_type:
            clauses.append("LOWER(engagement_type) = LOWER(?)")
            params.append(engagement_type)
        if remote_only:
            clauses.append("is_remote = 1")
        if batch_id is not None:
            clauses.append("batch_id = ?")
            params.append(batch_id)
        if query:
            like = f"%{query.strip()}%"
            clauses.append("(title LIKE ? OR company LIKE ? OR description LIKE ? OR skills_json LIKE ?)")
            params.extend([like, like, like, like])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        with self.connect() as conn:
            total = int(
                conn.execute(f"SELECT COUNT(*) FROM roles {where_sql}", params).fetchone()[0]
            )
            rows = conn.execute(
                f"""
                SELECT * FROM roles
                {where_sql}
                ORDER BY id DESC
                LIMIT ? OFFSET ?
                """,
                [*params, limit, offset],
            ).fetchall()

        return total, [self._row_to_role(row) for row in rows]

    def get_role(self, role_id: int) -> Optional[ContractRoleResponse]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM roles WHERE id = ?", (role_id,)).fetchone()
        return self._row_to_role(row) if row else None

    def get_batch(self, batch_id: int) -> Optional[BatchRunResponse]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM batches WHERE id = ?", (batch_id,)).fetchone()
        return self._row_to_batch(row) if row else None

    def list_batches(self, limit: int = 20, offset: int = 0) -> list[BatchRunResponse]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM batches ORDER BY id DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
        return [self._row_to_batch(row) for row in rows]

    def get_stats(self) -> dict[str, object]:
        with self.connect() as conn:
            total_roles = int(conn.execute("SELECT COUNT(*) FROM roles").fetchone()[0])
            total_batches = int(conn.execute("SELECT COUNT(*) FROM batches").fetchone()[0])
            by_source_rows = conn.execute(
                "SELECT source, COUNT(*) as cnt FROM roles GROUP BY source ORDER BY cnt DESC"
            ).fetchall()
            by_type_rows = conn.execute(
                "SELECT engagement_type, COUNT(*) as cnt FROM roles GROUP BY engagement_type ORDER BY cnt DESC"
            ).fetchall()
        return {
            "total_roles": total_roles,
            "total_batches": total_batches,
            "by_source": {row["source"]: row["cnt"] for row in by_source_rows},
            "by_engagement_type": {row["engagement_type"]: row["cnt"] for row in by_type_rows},
        }

    @staticmethod
    def _row_to_role(row: sqlite3.Row) -> ContractRoleResponse:
        return ContractRoleResponse(
            id=row["id"],
            batch_id=row["batch_id"],
            external_id=row["external_id"],
            source=row["source"],
            title=row["title"],
            company=row["company"],
            location=row["location"],
            is_remote=bool(row["is_remote"]),
            engagement_type=row["engagement_type"],
            budget_or_salary=row["budget_or_salary"],
            currency=row["currency"],
            description=row["description"],
            skills=json.loads(row["skills_json"] or "[]"),
            url=row["url"],
            posted_at=row["posted_at"],
            raw_metadata=json.loads(row["raw_metadata_json"] or "{}"),
            fetched_at=row["fetched_at"],
        )

    @staticmethod
    def _row_to_batch(row: sqlite3.Row) -> BatchRunResponse:
        raw_results = json.loads(row["source_results_json"] or "[]")
        return BatchRunResponse(
            id=row["id"],
            trigger=row["trigger"],
            batch_size_target=row["batch_size_target"],
            total_fetched_candidates=row["total_fetched_candidates"],
            new_roles_saved=row["new_roles_saved"],
            duplicates_skipped=row["duplicates_skipped"],
            status=row["status"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            source_results=[SourceFetchResult(**item) for item in raw_results],
        )
