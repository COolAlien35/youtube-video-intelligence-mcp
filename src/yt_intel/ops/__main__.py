"""Operational CLI (`python -m yt_intel.ops backup|integrity-check|quota-status`)."""

from __future__ import annotations

import argparse
import json
import sqlite3
from dataclasses import asdict
from pathlib import Path

from sqlalchemy import text

from yt_intel.config import get_settings, validate_settings
from yt_intel.quota import QuotaService
from yt_intel.storage import get_engine, init_db, session_scope


def _sqlite_path_from_url(database_url: str) -> Path:
    prefix = "sqlite:///"
    if not database_url.startswith(prefix):
        raise ValueError("Backup is only supported for local SQLite databases")
    return Path(database_url[len(prefix) :])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m yt_intel.ops")
    sub = parser.add_subparsers(dest="command", required=True)
    backup_p = sub.add_parser("backup", help="Create a consistent online SQLite backup")
    backup_p.add_argument("destination", type=Path, help="Destination SQLite file path")
    sub.add_parser("integrity-check", help="Verify SQLite integrity and WAL journal mode")
    sub.add_parser("quota-status", help="Print Pacific-day quota usage and caps")
    args = parser.parse_args(argv)

    settings = get_settings()
    validate_settings(settings)

    if args.command == "backup":
        src_path = _sqlite_path_from_url(settings.database_url)
        dest_path: Path = args.destination
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(src_path) as src_conn, sqlite3.connect(dest_path) as dst_conn:
            src_conn.backup(dst_conn)
        print(json.dumps({"status": "ok", "destination": str(dest_path)}))
        return 0

    engine = get_engine(settings)
    init_db(engine)
    try:
        if args.command == "integrity-check":
            with session_scope(engine) as session:
                integrity = session.execute(text("PRAGMA integrity_check")).scalar()
                journal_mode = session.execute(text("PRAGMA journal_mode")).scalar()
            ok = str(integrity).lower() == "ok"
            print(
                json.dumps(
                    {
                        "status": "ok" if ok else "degraded",
                        "integrity": integrity,
                        "journal_mode": journal_mode,
                    }
                )
            )
            return 0 if ok else 1

        if args.command == "quota-status":
            snap = QuotaService(engine, settings).remaining()
            print(json.dumps(asdict(snap), default=str))
            return 0
    finally:
        engine.dispose()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
