#!/usr/bin/env python3
"""
concurrency_demo.py  -  the showpiece for your viva.

Many buyers hit the SAME small tier at the SAME instant, twice:
  1. with the deliberately broken procedure (no row lock)  -> OVERSELLING
  2. with the real procedure sp_book_tickets (row lock)    -> exactly right

Run from the project root with the venv active:
    python tests/concurrency_demo.py
    python tests/concurrency_demo.py --buyers 60 --seats 15
"""
import argparse
import sys
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from backend.db import get_connection  # noqa: E402
from init_db import split_statements   # noqa: E402


def ensure_unsafe_procedure():
    conn = get_connection()
    with conn.cursor() as cur:
        for stmt in split_statements((ROOT / "sql" / "07_unsafe_demo.sql").read_text()):
            cur.execute(stmt)
    conn.close()


def make_tier(seats):
    tag = uuid.uuid4().hex[:8]
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute("INSERT INTO venues (name, city, capacity) VALUES (%s,'Demo City',100000)", (f"Demo Venue {tag}",))
        v = cur.lastrowid
        cur.execute("INSERT INTO events (venue_id,title,event_date) VALUES (%s,%s,%s)",
                    (v, f"Race Demo {tag}", datetime.now() + timedelta(days=5)))
        e = cur.lastrowid
        cur.execute("INSERT INTO ticket_tiers (event_id,tier_name,price,total_quantity,available_quantity) "
                    "VALUES (%s,'General',100,%s,%s)", (e, seats, seats))
        tier = cur.lastrowid
    conn.close()
    return tier


def make_users(n):
    conn = get_connection()
    ids = []
    with conn.cursor() as cur:
        for _ in range(n):
            tag = uuid.uuid4().hex[:10]
            cur.execute("INSERT INTO users (full_name,email) VALUES (%s,%s)", (f"Racer {tag}", f"{tag}@example.com"))
            ids.append(cur.lastrowid)
    conn.close()
    return ids


def race(procedure, tier, users):
    barrier = threading.Barrier(len(users))

    def buyer(uid):
        conn = get_connection()
        try:
            barrier.wait()
            with conn.cursor() as cur:
                cur.execute(f"CALL {procedure}(%s,%s,1,@b,@s)", (uid, tier))
        except Exception as exc:  # noqa: BLE001
            print("   (a buyer failed:", exc, ")")
        finally:
            conn.close()

    threads = [threading.Thread(target=buyer, args=(u,)) for u in users]
    [t.start() for t in threads]
    [t.join() for t in threads]

    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute("SELECT SUM(status='CONFIRMED') c, SUM(status='WAITLISTED') w FROM bookings WHERE tier_id=%s", (tier,))
        row = cur.fetchone()
        cur.execute("SELECT total_quantity t, available_quantity a FROM ticket_tiers WHERE tier_id=%s", (tier,))
        t = cur.fetchone()
    conn.close()
    return int(row["c"] or 0), int(row["w"] or 0), t["t"], t["a"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--buyers", type=int, default=40)
    ap.add_argument("--seats", type=int, default=10)
    a = ap.parse_args()

    ensure_unsafe_procedure()
    print(f"\n{a.buyers} buyers each try to buy 1 ticket from a tier with only {a.seats} seats, all at once.\n")

    for label, proc in (("WITHOUT row lock (broken)", "sp_book_tickets_UNSAFE"),
                        ("WITH row lock (real procedure)", "sp_book_tickets")):
        tier = make_tier(a.seats)
        users = make_users(a.buyers)
        confirmed, waitlisted, total, avail = race(proc, tier, users)
        verdict = "OK" if confirmed == a.seats else f"BUG: {confirmed - a.seats} seats SOLD TWICE"
        print(f"{label}")
        print(f"   confirmed={confirmed}  waitlisted={waitlisted}  seats={total}  "
              f"available_quantity={avail}   -> {verdict}\n")


if __name__ == "__main__":
    main()
