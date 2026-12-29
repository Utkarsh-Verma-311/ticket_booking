"""Database access: one short-lived connection per request, plain SQL (no ORM).

Connection settings come from environment variables / the .env file, so no
password is ever written in the source code.
"""
import os
import ssl
import time
from contextlib import contextmanager
from pathlib import Path

import pymysql
import pymysql.cursors
from dotenv import load_dotenv
from fastapi import HTTPException

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def get_connection():
    kwargs = dict(
        host=os.getenv("DB_HOST", "127.0.0.1"),
        port=int(os.getenv("DB_PORT", "3306")),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD", ""),
        database=os.getenv("DB_NAME", "ticket_booking"),
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        # autocommit ON: single statements commit themselves; the stored
        # procedures and create_event() open their own explicit transactions.
        autocommit=True,
        connect_timeout=10,
    )
    if os.getenv("DB_SSL", "").lower() in ("1", "true", "yes"):
        # Hosted MySQL (Aiven etc.) needs an encrypted connection. Give the
        # CA certificate either as a file path (DB_SSL_CA) or pasted text (DB_SSL_CA_PEM).
        pem = (os.getenv("DB_SSL_CA_PEM") or "").replace("\\n", "\n") or None
        kwargs["ssl"] = ssl.create_default_context(cafile=os.getenv("DB_SSL_CA") or None, cadata=pem)
    return pymysql.connect(**kwargs)


@contextmanager
def db():
    """with db() as conn: ...   (connection is always closed afterwards)"""
    conn = get_connection()
    try:
        yield conn
    finally:
        conn.close()


# ---------------------------------------------------------------------
# MySQL error  ->  HTTP error
# ---------------------------------------------------------------------
# Our stored procedures/triggers raise SQLSTATE 45000 (MySQL error 1644)
# with a message like "CONFLICT: booking is already cancelled".
TAG_TO_STATUS = {"INVALID": 400, "NOT_FOUND": 404, "CONFLICT": 409, "FORBIDDEN": 403}

ER_SIGNAL = 1644
ER_DUP_ENTRY = 1062
ER_CHECK_FAILED = 3819
ER_NO_REFERENCED = 1452
ER_ROW_REFERENCED = 1451
ER_DEADLOCK = 1213
ER_LOCK_TIMEOUT = 1205
ER_DATA_OUT_OF_RANGE = 1690


def translate_error(exc: pymysql.MySQLError) -> HTTPException:
    code = exc.args[0] if exc.args else 0
    msg = str(exc.args[1]) if len(exc.args) > 1 else str(exc)

    if code == ER_SIGNAL:
        tag, _, rest = msg.partition(": ")
        return HTTPException(TAG_TO_STATUS.get(tag, 400), rest or msg)
    if code == ER_DUP_ENTRY:
        return HTTPException(409, "That record already exists (duplicate value).")
    if code == ER_CHECK_FAILED:
        return HTTPException(400, "A value breaks a database rule (check constraint).")
    if code == ER_NO_REFERENCED:
        return HTTPException(400, "A referenced record does not exist.")
    if code == ER_ROW_REFERENCED:
        return HTTPException(409, "Record is in use and cannot be deleted.")
    if code in (ER_DEADLOCK, ER_LOCK_TIMEOUT):
        return HTTPException(503, "The system is busy, please try again.")
    if code == ER_DATA_OUT_OF_RANGE:
        return HTTPException(409, "Not enough tickets available.")
    print("Unhandled database error:", exc)  # shows in the server log
    return HTTPException(500, "Database error.")


def run_with_retry(fn, tries=3):
    """Run fn(); if MySQL picked us as a deadlock victim, try again."""
    for attempt in range(tries):
        try:
            return fn()
        except pymysql.MySQLError as exc:
            retryable = exc.args and exc.args[0] in (ER_DEADLOCK, ER_LOCK_TIMEOUT)
            if retryable and attempt < tries - 1:
                time.sleep(0.05 * (attempt + 1))
                continue
            raise translate_error(exc)
