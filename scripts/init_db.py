#!/usr/bin/env python3
"""
init_db.py - run the sql/*.sql files in order against the database in .env

Why does this exist?  The `mysql` command line is the normal way to run the
SQL files (see README), but on a hosted database (Render/Aiven/TiDB/...) you
often only have a connection URL.  This script gives you the same result from
Python, and understands the DELIMITER lines used by triggers/procedures.

Usage (from the project root, venv active):
    python scripts/init_db.py               # create DB + schema + triggers + procs + views + seed
    python scripts/init_db.py --no-seed     # everything except demo data
    python scripts/init_db.py --skip-create-db   # DB already exists (cloud hosts)
"""
import argparse
import os
import ssl
import sys
from pathlib import Path

import pymysql
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
SQL_DIR = ROOT / "sql"
load_dotenv(ROOT / ".env")

FILES = [
    "00_database.sql",
    "01_schema.sql",
    "02_triggers.sql",
    "03_procedures.sql",
    "04_views.sql",
    "05_seed.sql",
]


def split_statements(text: str):
    """Yield statements, honouring `DELIMITER xx` lines and skipping
    full-line `--` comments (which may contain semicolons)."""
    delimiter = ";"
    buf = ""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.upper().startswith("DELIMITER "):
            delimiter = stripped.split(None, 1)[1].strip()
            continue
        if stripped.startswith("--") or stripped == "":
            if not buf:
                continue
            if stripped.startswith("--"):
                continue
        buf += line + "\n"
        while delimiter in buf:
            stmt, buf = buf.split(delimiter, 1)
            if stmt.strip():
                yield stmt.strip()
    if buf.strip():
        yield buf.strip()


def connect(with_db: bool):
    kwargs = dict(
        host=os.getenv("DB_HOST", "127.0.0.1"),
        port=int(os.getenv("DB_PORT", "3306")),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD", ""),
        autocommit=True,
        charset="utf8mb4",
    )
    if with_db:
        kwargs["database"] = os.getenv("DB_NAME", "ticket_booking")
    if os.getenv("DB_SSL", "").lower() in ("1", "true", "yes"):
        pem = (os.getenv("DB_SSL_CA_PEM") or "").replace("\\n", "\n") or None
        kwargs["ssl"] = ssl.create_default_context(cafile=os.getenv("DB_SSL_CA") or None, cadata=pem)
    return pymysql.connect(**kwargs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-seed", action="store_true", help="skip 05_seed.sql")
    ap.add_argument("--skip-create-db", action="store_true",
                    help="skip 00_database.sql (database already exists)")
    args = ap.parse_args()

    files = list(FILES)
    if args.skip_create_db:
        files.remove("00_database.sql")
    if args.no_seed:
        files.remove("05_seed.sql")

    conn = connect(with_db=args.skip_create_db)
    cur = conn.cursor()
    db_name = os.getenv("DB_NAME", "ticket_booking")

    for name in files:
        print(f"-> running {name} ...", end=" ", flush=True)
        count = 0
        for stmt in split_statements((SQL_DIR / name).read_text(encoding="utf-8")):
            try:
                cur.execute(stmt)
            except pymysql.MySQLError as exc:
                print(f"\n\nFAILED in {name}:\n{stmt[:400]}\n\n{exc}")
                sys.exit(1)
            count += 1
            if name == "00_database.sql":
                conn.select_db(db_name)
        print(f"{count} statements OK")

    cur.execute("SHOW TABLES")
    tables = [r[0] for r in cur.fetchall()]
    print("\nDone. Tables:", ", ".join(tables))
    conn.close()


if __name__ == "__main__":
    main()
