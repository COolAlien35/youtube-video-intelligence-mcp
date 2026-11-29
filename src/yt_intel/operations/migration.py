"""Idempotent SQLite migration for Phase 6 operation columns.

``Base.metadata.create_all()`` does not add columns to a table that already
exists. This helper alters pre-Phase-6 ``operations`` and ``operation_items``
tables in place and is safe to run more than once.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.engine import Connection, Engine

_OPERATION_COLUMNS: tuple[tuple[str, str], ...] = (
    ("snapshot_json", "TEXT NOT NULL DEFAULT '{}'"),
    ("snapshot_digest", "TEXT NOT NULL DEFAULT ''"),
    ("channel_id", "TEXT NOT NULL DEFAULT ''"),
    ("google_sub", "TEXT NOT NULL DEFAULT ''"),
    ("planned_units", "INTEGER NOT NULL DEFAULT 0"),
    ("committed_units", "INTEGER NOT NULL DEFAULT 0"),
    ("resume_count", "INTEGER NOT NULL DEFAULT 0"),
    ("error_code", "TEXT"),
    ("completed_at", "DATETIME"),
)

_ITEM_COLUMNS: tuple[tuple[str, str], ...] = (
    ("error_code", "TEXT"),
    ("attempts", "INTEGER NOT NULL DEFAULT 0"),
)


def _column_names(conn: Connection, table: str) -> set[str]:
    if table not in {"operations", "operation_items"}:
        raise ValueError(f"unsupported table: {table}")
    rows = conn.exec_driver_sql(f"PRAGMA table_info({table})").fetchall()
    return {str(row[1]) for row in rows}


def migrate_operations_tables(engine: Engine) -> None:
    """Create missing tables, then add Phase 6 columns when they are absent."""
    from yt_intel.storage import init_db

    init_db(engine)
    with engine.begin() as conn:
        operation_columns = _column_names(conn, "operations")
        if operation_columns:
            for name, ddl in _OPERATION_COLUMNS:
                if name not in operation_columns:
                    conn.exec_driver_sql(f"ALTER TABLE operations ADD COLUMN {name} {ddl}")
            conn.exec_driver_sql(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_operations_proposal "
                "ON operations(proposal_id)"
            )
        item_columns = _column_names(conn, "operation_items")
        if item_columns:
            for name, ddl in _ITEM_COLUMNS:
                if name not in item_columns:
                    conn.exec_driver_sql(f"ALTER TABLE operation_items ADD COLUMN {name} {ddl}")
