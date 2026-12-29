"""Tests of the DATABASE layer: constraints, triggers, stored procedures,
and (most importantly) behaviour under concurrency."""
import random
import threading
from datetime import datetime, timedelta

import pymysql
import pytest

from backend.db import get_connection
from conftest import Factory, sqlstate_message


# ---------------------------------------------------------------- booking
def test_book_confirms_and_decrements(f):
    tier, _ = f.tier(10, price=250)
    u = f.user()
    r = f.book(u, tier, 3)
    assert r["status"] == "CONFIRMED"
    assert f.available(tier) == 7
    b = f.one("SELECT total_amount t FROM bookings WHERE booking_id=%s", (r["booking_id"],))
    assert float(b["t"]) == 750.0


def test_waitlist_when_not_enough_seats(f):
    tier, _ = f.tier(4)
    a, b = f.user(), f.user()
    assert f.book(a, tier, 3)["status"] == "CONFIRMED"
    r = f.book(b, tier, 2)                      # only 1 left
    assert r["status"] == "WAITLISTED"
    assert f.available(tier) == 1               # waitlisting reserves nothing


def test_fifo_no_queue_jumping(f):
    """A seat is free, but someone is already queued -> newcomer must queue too."""
    tier, _ = f.tier(4)
    a, b, c = f.user(), f.user(), f.user()
    f.book(a, tier, 3)                          # 1 left
    assert f.book(b, tier, 2)["status"] == "WAITLISTED"
    assert f.book(c, tier, 1)["status"] == "WAITLISTED"   # would fit, but must wait
    assert f.available(tier) == 1


def test_cancel_promotes_waitlist_in_order(f):
    tier, _ = f.tier(4)
    a, b, c = f.user(), f.user(), f.user()
    ba = f.book(a, tier, 4)["booking_id"]       # sold out
    bb = f.book(b, tier, 3)["booking_id"]       # queue #1
    bc = f.book(c, tier, 1)["booking_id"]       # queue #2
    promoted = f.cancel(ba, a)                  # frees 4 -> b(3) then c(1)
    assert promoted == 2
    assert f.status(bb) == "CONFIRMED" and f.status(bc) == "CONFIRMED"
    assert f.available(tier) == 0


def test_head_of_line_blocking_is_strict_fifo(f):
    """Head needs 3, only 2 free -> nobody behind them is promoted."""
    tier, _ = f.tier(5)
    a, b, c, d = f.user(), f.user(), f.user(), f.user()
    ba = f.book(a, tier, 2)["booking_id"]
    f.book(b, tier, 3)                          # sold out (5/5)
    bc = f.book(c, tier, 3)["booking_id"]       # queue #1 (needs 3)
    bd = f.book(d, tier, 1)["booking_id"]       # queue #2 (needs 1)
    assert f.cancel(ba, a) == 0                 # only 2 freed, head needs 3
    assert f.status(bc) == "WAITLISTED" and f.status(bd) == "WAITLISTED"
    assert f.available(tier) == 2


def test_cancel_waitlisted_booking_changes_no_seats(f):
    tier, _ = f.tier(2)
    a, b = f.user(), f.user()
    f.book(a, tier, 2)
    bw = f.book(b, tier, 1)["booking_id"]
    before = f.available(tier)
    assert f.cancel(bw, b) == 0
    assert f.status(bw) == "CANCELLED"
    assert f.available(tier) == before


def test_cancel_rules(f):
    tier, _ = f.tier(5)
    a, b = f.user(), f.user()
    bk = f.book(a, tier, 1)["booking_id"]
    with pytest.raises(pymysql.MySQLError) as e:
        f.cancel(bk, b)                         # not the owner
    assert "FORBIDDEN" in sqlstate_message(e)
    f.cancel(bk, a)
    with pytest.raises(pymysql.MySQLError) as e:
        f.cancel(bk, a)                         # twice
    assert "already cancelled" in sqlstate_message(e)
    with pytest.raises(pymysql.MySQLError) as e:
        f.cancel(99999999, a)
    assert "NOT_FOUND" in sqlstate_message(e)


def test_booking_validation(f):
    tier, _ = f.tier(10)
    u = f.user()
    for bad in (0, 7, -1):
        with pytest.raises(pymysql.MySQLError) as e:
            f.book(u, tier, bad)
        assert "INVALID" in sqlstate_message(e)
    with pytest.raises(pymysql.MySQLError) as e:
        f.book(99999999, tier, 1)
    assert "user does not exist" in sqlstate_message(e)
    with pytest.raises(pymysql.MySQLError) as e:
        f.book(u, 99999999, 1)
    assert "tier does not exist" in sqlstate_message(e)
    assert f.available(tier) == 10              # nothing leaked


def test_cannot_book_past_or_cancelled_event(f, conn):
    tier, event = f.tier(10)
    u = f.user()
    with conn.cursor() as cur:
        cur.execute("UPDATE events SET event_date=%s WHERE event_id=%s",
                    (datetime.now() - timedelta(days=1), event))
    with pytest.raises(pymysql.MySQLError) as e:
        f.book(u, tier, 1)
    assert "already taken place" in sqlstate_message(e)

    tier2, event2 = f.tier(10)
    with conn.cursor() as cur:
        cur.execute("CALL sp_cancel_event(%s,@n)", (event2,))
    with pytest.raises(pymysql.MySQLError) as e:
        f.book(u, tier2, 1)
    assert "cancelled" in sqlstate_message(e)


# ------------------------------------------------------------ state machine
def test_state_machine_trigger(f, conn):
    tier, _ = f.tier(5)
    a = f.user()
    bk = f.book(a, tier, 1)["booking_id"]
    f.cancel(bk, a)
    with conn.cursor() as cur:
        with pytest.raises(pymysql.MySQLError) as e:
            cur.execute("UPDATE bookings SET status='CONFIRMED' WHERE booking_id=%s", (bk,))
        assert "cancelled booking cannot change state" in sqlstate_message(e)

    b2 = f.book(a, tier, 1)["booking_id"]
    with conn.cursor() as cur:
        with pytest.raises(pymysql.MySQLError) as e:
            cur.execute("UPDATE bookings SET status='WAITLISTED' WHERE booking_id=%s", (b2,))
        assert "back to the waitlist" in sqlstate_message(e)
        with pytest.raises(pymysql.MySQLError) as e:
            cur.execute("UPDATE bookings SET quantity=5 WHERE booking_id=%s", (b2,))
        assert "immutable" in sqlstate_message(e)
        with pytest.raises(pymysql.MySQLError) as e:
            cur.execute("INSERT INTO bookings (user_id,tier_id,quantity,status,total_amount) "
                        "VALUES (%s,%s,1,'CANCELLED',0)", (a, tier))
        assert "cannot be created as CANCELLED" in sqlstate_message(e)


def test_audit_log_written_by_triggers(f):
    tier, _ = f.tier(1)
    a, b = f.user(), f.user()
    ba = f.book(a, tier, 1)["booking_id"]
    bb = f.book(b, tier, 1)["booking_id"]       # waitlisted
    f.cancel(ba, a)                             # a cancelled, b promoted
    la = [(r["old_status"], r["new_status"]) for r in
          f.sql("SELECT * FROM booking_status_log WHERE booking_id=%s ORDER BY log_id", (ba,))]
    lb = [(r["old_status"], r["new_status"]) for r in
          f.sql("SELECT * FROM booking_status_log WHERE booking_id=%s ORDER BY log_id", (bb,))]
    assert la == [(None, "CONFIRMED"), ("CONFIRMED", "CANCELLED")]
    assert lb == [(None, "WAITLISTED"), ("WAITLISTED", "CONFIRMED")]


# -------------------------------------------------------------- constraints
def test_constraints(f, conn):
    tier, event = f.tier(10, venue_capacity=100)
    with conn.cursor() as cur:
        # CHECK: negative price
        with pytest.raises(pymysql.MySQLError) as e:
            cur.execute("INSERT INTO ticket_tiers (event_id,tier_name,price,total_quantity,available_quantity)"
                        " VALUES (%s,'Bad',-5,1,1)", (event,))
        assert e.value.args[0] == 3819
        # trigger: venue capacity (10 already + 95 > 100)
        with pytest.raises(pymysql.MySQLError) as e:
            cur.execute("INSERT INTO ticket_tiers (event_id,tier_name,price,total_quantity,available_quantity)"
                        " VALUES (%s,'Huge',10,95,95)", (event,))
        assert "exceed the venue capacity" in sqlstate_message(e)
        # UNIQUE: same tier name twice for one event
        with pytest.raises(pymysql.MySQLError) as e:
            cur.execute("INSERT INTO ticket_tiers (event_id,tier_name,price,total_quantity,available_quantity)"
                        " VALUES (%s,'General',10,1,1)", (event,))
        assert e.value.args[0] == 1062
        # UNIQUE: duplicate e-mail
        u = f.one("SELECT email FROM users LIMIT 1")["email"]
        with pytest.raises(pymysql.MySQLError) as e:
            cur.execute("INSERT INTO users (full_name,email) VALUES ('Dup User',%s)", (u,))
        assert e.value.args[0] == 1062
        # CHECK: bad e-mail
        with pytest.raises(pymysql.MySQLError) as e:
            cur.execute("INSERT INTO users (full_name,email) VALUES ('Bad Mail','not-an-email')")
        assert e.value.args[0] == 3819
        # FK RESTRICT: cannot delete a venue that hosts events
        v = f.one("SELECT venue_id FROM events WHERE event_id=%s", (event,))["venue_id"]
        with pytest.raises(pymysql.MySQLError) as e:
            cur.execute("DELETE FROM venues WHERE venue_id=%s", (v,))
        assert e.value.args[0] == 1451
        # Safety net: available can never be forced negative
        with pytest.raises(pymysql.MySQLError):
            cur.execute("UPDATE ticket_tiers SET available_quantity = available_quantity - 999 "
                        "WHERE tier_id=%s", (tier,))


def test_cancel_event_voids_everything(f):
    tier, event = f.tier(2)
    a, b, c = f.user(), f.user(), f.user()
    f.book(a, tier, 2)
    f.book(b, tier, 1)                           # waitlisted
    ba = f.book(c, tier, 1)["booking_id"]        # waitlisted
    with f.conn.cursor() as cur:
        cur.execute("CALL sp_cancel_event(%s,@n)", (event,))
        cur.execute("SELECT @n n")
        assert cur.fetchone()["n"] == 3
    assert f.available(tier) == 2
    assert f.status(ba) == "CANCELLED"
    with f.conn.cursor() as cur:
        with pytest.raises(pymysql.MySQLError) as e:
            cur.execute("CALL sp_cancel_event(%s,@n)", (event,))
        assert "already cancelled" in sqlstate_message(e)


# ------------------------------------------------------------- concurrency
def _run_threads(n, target):
    barrier = threading.Barrier(n)
    errors = []

    def wrapper(i):
        c = get_connection()
        try:
            barrier.wait()                       # everybody starts at once
            target(Factory(c), i)
        except Exception as exc:                 # noqa: BLE001
            errors.append(exc)
        finally:
            c.close()

    threads = [threading.Thread(target=wrapper, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return errors


def test_no_overselling_under_concurrency(f):
    """40 people click 'buy 1' on the same 10-seat tier at the same instant."""
    tier, _ = f.tier(10)
    users = [f.user() for _ in range(40)]

    errors = _run_threads(40, lambda fx, i: fx.book(users[i], tier, 1))

    assert errors == []
    counts = {r["status"]: r["n"] for r in f.sql(
        "SELECT status, COUNT(*) n FROM bookings WHERE tier_id=%s GROUP BY status", (tier,))}
    assert counts.get("CONFIRMED") == 10
    assert counts.get("WAITLISTED") == 30
    assert f.available(tier) == 0


def test_invariants_hold_under_random_book_and_cancel(f):
    """Random mix of bookings/cancellations from 24 concurrent clients.
    After the dust settles the books must balance exactly."""
    total = 12
    tier, _ = f.tier(total)
    users = [f.user() for _ in range(24)]

    def client(fx, i):
        rnd = random.Random(i)
        mine = []
        for _ in range(6):
            if mine and rnd.random() < 0.4:
                fx.cancel(mine.pop(rnd.randrange(len(mine))), users[i])
            else:
                mine.append(fx.book(users[i], tier, rnd.randint(1, 4))["booking_id"])

    errors = _run_threads(24, client)
    assert errors == []

    held = f.one("SELECT COALESCE(SUM(quantity),0) h FROM bookings "
                 "WHERE tier_id=%s AND status='CONFIRMED'", (tier,))["h"]
    avail = f.available(tier)
    assert held + avail == total, "seat accounting is broken"      # nothing lost or created
    head = f.one("SELECT quantity q FROM bookings WHERE tier_id=%s AND status='WAITLISTED' "
                 "ORDER BY booking_id LIMIT 1", (tier,))
    if head:                                                       # queue head must NOT fit
        assert head["q"] > avail, "someone could have been promoted but was not"
