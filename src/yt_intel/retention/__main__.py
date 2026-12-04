"""CLI entrypoint for retention cleanup (`python -m yt_intel.retention run-once`)."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict

from yt_intel.config import get_settings, validate_settings
from yt_intel.storage import get_engine, init_db

from .runner import RetentionRunner


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m yt_intel.retention")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("run-once", help="Run all retention cleanup jobs once and print summary")
    args = parser.parse_args(argv)

    if args.command == "run-once":
        settings = get_settings()
        validate_settings(settings)
        engine = get_engine(settings)
        init_db(engine)
        try:
            report = RetentionRunner(engine, settings).run_once()
        finally:
            engine.dispose()
        print(json.dumps(asdict(report), default=str))
        return 1 if report.errors else 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
