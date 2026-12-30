"""Command line: ``kharcha serve``, ``kharcha demo`` and ``kharcha backup``."""

from __future__ import annotations

import argparse
import sqlite3
import sys
from contextlib import closing
from datetime import date
from pathlib import Path

import uvicorn

from kharcha import __version__
from kharcha.app import create_app
from kharcha.config import Settings
from kharcha.demo import load_demo
from kharcha.services.ledger import Invalid


def backup(source: Path, target: Path) -> int:
    """Copy through SQLite, because a plain file copy can miss recent changes."""
    if not source.exists():
        print(f"There is no database at {source}", file=sys.stderr)
        return 1
    if target.exists():
        print(f"{target} already exists. Choose another name.", file=sys.stderr)
        return 1
    with closing(sqlite3.connect(source)) as old, closing(sqlite3.connect(target)) as new:
        old.backup(new)
    print(f"Backed up to {target}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kharcha", description="A personal expense tracker.")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (
        ("serve", "start the app"),
        ("demo", "fill an empty database with invented data"),
        ("backup", "copy the database to another file, even while the app is running"),
    ):
        command = commands.add_parser(name, help=text)
        command.add_argument("--db", type=Path, help="database file (default: $KHARCHA_DB)")
        if name == "serve":
            command.add_argument("--host", default="127.0.0.1")
            command.add_argument("--port", type=int, default=8000)
        if name == "backup":
            command.add_argument("target", type=Path, help="file to write")
    args = parser.parse_args(argv)

    settings = Settings(database=args.db) if args.db else Settings()
    if args.command == "backup":
        return backup(settings.database, args.target)
    app = create_app(settings)
    if args.command == "demo":
        try:
            with app.state.sessions.begin() as session:
                load_demo(session, date.today())
        except Invalid as exc:
            print(exc, file=sys.stderr)
            return 1
        finally:
            app.state.engine.dispose()
        print(f"Demo data written to {settings.database}")
        return 0
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
