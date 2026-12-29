"""Shared helpers for the tests.  They run against the REAL database in .env
(each test creates its own uniquely-named venue/event/users, so the seed data
is never touched).

    pytest -v                       # from the project root, venv active
"""
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import pymysql
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backend.db import get_connection  # noqa: E402


@pytest.fixture()
def conn():
    c = get_connection()
    yield c
    c.close()


class Factory:
    def __init__(self, conn):
        self.conn = conn

    def sql(self, query, params=()):
        with self.conn.cursor() as cur:
            cur.execute(query, params)
            return cur.fetchall()

    def one(self, query, params=()):
        rows = self.sql(query, params)
        return rows[0] if rows else None

    def user(self):
        tag = uuid.uuid4().hex[:10]
        with self.conn.cursor() as cur:
            cur.execute("INSERT INTO users (full_name, email) VALUES (%s,%s)",
                        (f"Test {tag}", f"{tag}@example.com"))
            return cur.lastrowid

    def tier(self, seats, price=100, days_ahead=10, venue_capacity=1000):
        tag = uuid.uuid4().hex[:10]
        with self.conn.cursor() as cur:
            cur.execute("INSERT INTO venues (name, city, capacity) VALUES (%s,%s,%s)",
                        (f"Venue {tag}", "Testville", venue_capacity))
            venue_id = cur.lastrowid
            cur.execute("INSERT INTO events (venue_id, title, event_date) VALUES (%s,%s,%s)",
                        (venue_id, f"Event {tag}", datetime.now() + timedelta(days=days_ahead)))
            event_id = cur.lastrowid
            cur.execute("INSERT INTO ticket_tiers (event_id, tier_name, price, total_quantity, available_quantity) "
                        "VALUES (%s,'General',%s,%s,%s)", (event_id, price, seats, seats))
            return cur.lastrowid, event_id

    def book(self, user_id, tier_id, qty):
        with self.conn.cursor() as cur:
            cur.execute("CALL sp_book_tickets(%s,%s,%s,@b,@s)", (user_id, tier_id, qty))
            cur.execute("SELECT @b AS booking_id, @s AS status")
            return cur.fetchone()

    def cancel(self, booking_id, user_id):
        with self.conn.cursor() as cur:
            cur.execute("CALL sp_cancel_booking(%s,%s,@p)", (booking_id, user_id))
            cur.execute("SELECT @p AS promoted")
            return cur.fetchone()["promoted"]

    def available(self, tier_id):
        return self.one("SELECT available_quantity a FROM ticket_tiers WHERE tier_id=%s", (tier_id,))["a"]

    def status(self, booking_id):
        return self.one("SELECT status s FROM bookings WHERE booking_id=%s", (booking_id,))["s"]


@pytest.fixture()
def f(conn):
    return Factory(conn)


def sqlstate_message(exc_info):
    """Return the text of a MySQL SIGNAL error."""
    return str(exc_info.value.args[1])
