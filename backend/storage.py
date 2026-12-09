"""SQLite persistence for locked base LaTeX, working buffer, and SHA-256 caches."""

from __future__ import annotations

import hashlib
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp."""
    return datetime.now(timezone.utc).isoformat()


def compute_sha256(text: str) -> str:
    """Compute a UTF-8 SHA-256 hex digest for arbitrary text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


PROMPT_VERSION = "v2"


def compute_tailor_hash(base_tex: str, compacted_jd: str, model_id: str) -> str:
    """Compute a collision-resistant SHA-256 cache key for (base_tex, compacted_jd, model_id)."""
    canonical = (
        f"v:{PROMPT_VERSION}\0"
        f"base:{len(base_tex)}:{base_tex}\0"
        f"jd:{len(compacted_jd)}:{compacted_jd}\0"
        f"model:{model_id}"
    )
    return compute_sha256(canonical)


@dataclass(frozen=True)
class BaseTexRecord:
    """Stored base LaTeX record."""

    base_tex: str
    updated_at: Optional[str]


@dataclass(frozen=True)
class TailorCacheEntry:
    """Cached tailored LaTeX output."""

    cache_hash: str
    model_id: str
    working_tex: str
    created_at: str
    hit_count: int


class Storage:
    """Thread-safe SQLite store for resume state and AI token-saving caches."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS app_state (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS tailor_cache (
                    cache_hash TEXT PRIMARY KEY,
                    model_id TEXT NOT NULL,
                    base_tex_hash TEXT NOT NULL,
                    compacted_jd_hash TEXT NOT NULL,
                    working_tex TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    hit_count INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS image_jd_cache (
                    image_sha256 TEXT PRIMARY KEY,
                    compacted_jd TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    def get_base_tex(self) -> BaseTexRecord:
        """Read the locked base LaTeX code; never reads working_tex."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value, updated_at FROM app_state WHERE key = 'base_tex'"
            ).fetchone()
        if row is None:
            return BaseTexRecord(base_tex="", updated_at=None)
        return BaseTexRecord(base_tex=row["value"], updated_at=row["updated_at"])

    def save_base_tex(self, base_tex: str) -> BaseTexRecord:
        """Explicitly overwrite the locked base LaTeX code."""
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO app_state (key, value, updated_at)
                VALUES ('base_tex', ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                (base_tex, now),
            )
        return BaseTexRecord(base_tex=base_tex, updated_at=now)

    def get_working_tex(self) -> tuple[str, Optional[str]]:
        """Read the separate working LaTeX buffer."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value, updated_at FROM app_state WHERE key = 'working_tex'"
            ).fetchone()
        if row is None:
            return "", None
        return str(row["value"]), str(row["updated_at"])

    def save_working_tex(self, working_tex: str) -> str:
        """Persist the working LaTeX buffer without modifying base_tex."""
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO app_state (key, value, updated_at)
                VALUES ('working_tex', ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                (working_tex, now),
            )
        return now

    def get_cached_tailor(self, cache_hash: str) -> Optional[TailorCacheEntry]:
        """Look up a previously tailored LaTeX resume by SHA-256 hash."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT cache_hash, model_id, working_tex, created_at, hit_count
                FROM tailor_cache
                WHERE cache_hash = ?
                """,
                (cache_hash,),
            ).fetchone()
            if row is None:
                return None
            new_hits = int(row["hit_count"]) + 1
            conn.execute(
                "UPDATE tailor_cache SET hit_count = ? WHERE cache_hash = ?",
                (new_hits, cache_hash),
            )
        return TailorCacheEntry(
            cache_hash=row["cache_hash"],
            model_id=row["model_id"],
            working_tex=row["working_tex"],
            created_at=row["created_at"],
            hit_count=new_hits,
        )

    def save_cached_tailor(
        self,
        cache_hash: str,
        model_id: str,
        base_tex: str,
        compacted_jd: str,
        working_tex: str,
    ) -> None:
        """Store tailored LaTeX in cache for future zero-token hits."""
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tailor_cache (
                    cache_hash, model_id, base_tex_hash, compacted_jd_hash,
                    working_tex, created_at, hit_count
                )
                VALUES (?, ?, ?, ?, ?, ?, 0)
                ON CONFLICT(cache_hash) DO UPDATE SET
                    working_tex = excluded.working_tex
                """,
                (
                    cache_hash,
                    model_id,
                    compute_sha256(base_tex),
                    compute_sha256(compacted_jd),
                    working_tex,
                    now,
                ),
            )

    def get_cached_image_jd(self, image_sha256: str) -> Optional[str]:
        """Return previously extracted compacted JD text for an image SHA-256."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT compacted_jd FROM image_jd_cache WHERE image_sha256 = ?",
                (image_sha256,),
            ).fetchone()
        return str(row["compacted_jd"]) if row is not None else None

    def save_cached_image_jd(self, image_sha256: str, compacted_jd: str) -> None:
        """Cache compacted JD extracted from an image upload."""
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO image_jd_cache (image_sha256, compacted_jd, created_at)
                VALUES (?, ?, ?)
                ON CONFLICT(image_sha256) DO UPDATE SET
                    compacted_jd = excluded.compacted_jd
                """,
                (image_sha256, compacted_jd, now),
            )

    def get_cache_stats(self) -> dict[str, int]:
        """Return total cached tailor entries and cumulative cache hits."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS entries,
                    COALESCE(SUM(hit_count), 0) AS total_hits
                FROM tailor_cache
                """
            ).fetchone()
        return {
            "cached_entries": int(row["entries"]) if row else 0,
            "total_cache_hits": int(row["total_hits"]) if row else 0,
        }
