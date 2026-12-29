"""
Event Ticket Booking API  (FastAPI + MySQL, plain SQL)

Run from the project root:
    uvicorn backend.main:app --reload
Then open http://127.0.0.1:8000        (the website)
         http://127.0.0.1:8000/docs    (interactive API documentation)

All the important logic (locking, waitlist, state machine) lives in the
DATABASE (sql/03_procedures.sql, sql/02_triggers.sql).  This file only
validates input, calls the procedures and shapes the JSON.
"""
import os
import re
import secrets
from datetime import datetime
from pathlib import Path
from typing import List, Optional

import pymysql
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from .db import db, run_with_retry, translate_error

ADMIN_KEY = os.getenv("ADMIN_KEY", "admin123")
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

app = FastAPI(title="Event Ticket Booking API", version="1.0.0")

# Same-origin in production (FastAPI serves the website too). CORS is only
# needed if you open the HTML files from another port while developing.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# =====================================================================
# Request models (validation happens BEFORE the database is touched)
# =====================================================================
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
PHONE_RE = re.compile(r"^\+?\d{7,15}$")


class UserIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=100)
    email: str = Field(max_length=150)
    phone: Optional[str] = None

    @field_validator("full_name")
    @classmethod
    def _name(cls, v):
        return v.strip()

    @field_validator("email")
    @classmethod
    def _email(cls, v):
        v = v.strip().lower()
        if not EMAIL_RE.match(v):
            raise ValueError("enter a valid email address")
        return v

    @field_validator("phone")
    @classmethod
    def _phone(cls, v):
        if v is None or v.strip() == "":
            return None
        v = v.strip().replace(" ", "")
        if not PHONE_RE.match(v):
            raise ValueError("phone must be 7-15 digits (optional leading +)")
        return v


class VenueIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    city: str = Field(min_length=2, max_length=80)
    address: Optional[str] = Field(default=None, max_length=255)
    capacity: int = Field(gt=0, le=200000)


class TierIn(BaseModel):
    tier_name: str = Field(min_length=1, max_length=50)
    price: float = Field(ge=0, le=1_000_000)
    total_quantity: int = Field(gt=0, le=100000)


class EventIn(BaseModel):
    venue_id: int
    title: str = Field(min_length=2, max_length=150)
    description: Optional[str] = Field(default=None, max_length=2000)
    event_date: datetime
    tiers: List[TierIn] = Field(min_length=1, max_length=10)

    @field_validator("event_date")
    @classmethod
    def _future(cls, v):
        if v <= datetime.now():
            raise ValueError("event date must be in the future")
        return v


class BookingIn(BaseModel):
    user_id: int
    tier_id: int
    quantity: int = Field(ge=1, le=6)


class CancelIn(BaseModel):
    user_id: int


# =====================================================================
# Admin guard: send header  X-Admin-Key: <ADMIN_KEY>
# =====================================================================
def require_admin(x_admin_key: str = Header(default="")):
    if not secrets.compare_digest(x_admin_key, ADMIN_KEY):
        raise HTTPException(401, "Admin key missing or wrong.")


# =====================================================================
# Helpers
# =====================================================================
def fetch_all(sql, params=()):
    def go():
        with db() as conn, conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall()
    return run_with_retry(go)


def fetch_one(sql, params=()):
    def go():
        with db() as conn, conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchone()
    return run_with_retry(go)


# =====================================================================
# Health
# =====================================================================
@app.get("/api/health")
def health():
    row = fetch_one("SELECT 1 AS ok, NOW() AS server_time")
    return {"status": "ok", "database": bool(row["ok"]), "server_time": row["server_time"]}


# =====================================================================
# Users  (no passwords: this is a course project, identity = email)
# =====================================================================
@app.post("/api/users", status_code=201)
def register_user(body: UserIn):
    def go():
        with db() as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO users (full_name, email, phone) VALUES (%s, %s, %s)",
                (body.full_name, body.email, body.phone),
            )
            cur.execute("SELECT * FROM users WHERE user_id = %s", (cur.lastrowid,))
            return cur.fetchone()
    return run_with_retry(go)


@app.get("/api/users/lookup")
def lookup_user(email: str):
    row = fetch_one("SELECT * FROM users WHERE email = %s", (email.strip().lower(),))
    if not row:
        raise HTTPException(404, "No account with that email. Please register first.")
    return row


@app.get("/api/users/{user_id}/bookings")
def user_bookings(user_id: int):
    if not fetch_one("SELECT 1 FROM users WHERE user_id = %s", (user_id,)):
        raise HTTPException(404, "User not found.")
    return fetch_all(
        "SELECT * FROM v_user_bookings WHERE user_id = %s ORDER BY created_at DESC, booking_id DESC",
        (user_id,),
    )


# =====================================================================
# Venues & events (browse = public, create/cancel = admin)
# =====================================================================
@app.get("/api/venues")
def list_venues():
    return fetch_all("SELECT * FROM venues ORDER BY city, name")


@app.post("/api/venues", status_code=201, dependencies=[Depends(require_admin)])
def create_venue(body: VenueIn):
    def go():
        with db() as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO venues (name, city, address, capacity) VALUES (%s,%s,%s,%s)",
                (body.name.strip(), body.city.strip(), body.address, body.capacity),
            )
            cur.execute("SELECT * FROM venues WHERE venue_id = %s", (cur.lastrowid,))
            return cur.fetchone()
    return run_with_retry(go)


@app.get("/api/events")
def list_events(city: Optional[str] = None, q: Optional[str] = Query(default=None, max_length=100)):
    """Upcoming, active events with live availability."""
    sql = ("SELECT * FROM v_event_summary "
           "WHERE status = 'ACTIVE' AND event_date > NOW()")
    params = []
    if city:
        sql += " AND city = %s"
        params.append(city)
    if q:
        sql += " AND (title LIKE %s OR venue_name LIKE %s)"
        params += [f"%{q}%", f"%{q}%"]
    sql += " ORDER BY event_date"
    return fetch_all(sql, params)


@app.get("/api/cities")
def list_cities():
    rows = fetch_all(
        "SELECT DISTINCT city FROM v_event_summary "
        "WHERE status='ACTIVE' AND event_date > NOW() ORDER BY city")
    return [r["city"] for r in rows]


@app.get("/api/events/{event_id}")
def event_detail(event_id: int):
    event = fetch_one("SELECT * FROM v_event_summary WHERE event_id = %s", (event_id,))
    if not event:
        raise HTTPException(404, "Event not found.")
    event["tiers"] = fetch_all(
        "SELECT * FROM v_tier_availability WHERE event_id = %s ORDER BY price", (event_id,))
    return event


@app.post("/api/events", status_code=201, dependencies=[Depends(require_admin)])
def create_event(body: EventIn):
    """Create an event AND its tiers in ONE transaction: all or nothing."""
    def go():
        with db() as conn:
            conn.begin()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "INSERT INTO events (venue_id, title, description, event_date) "
                        "VALUES (%s,%s,%s,%s)",
                        (body.venue_id, body.title.strip(), body.description, body.event_date),
                    )
                    event_id = cur.lastrowid
                    for t in body.tiers:
                        cur.execute(
                            "INSERT INTO ticket_tiers "
                            "(event_id, tier_name, price, total_quantity, available_quantity) "
                            "VALUES (%s,%s,%s,%s,%s)",
                            (event_id, t.tier_name.strip(), t.price,
                             t.total_quantity, t.total_quantity),
                        )
                conn.commit()
                return event_id
            except Exception:
                conn.rollback()
                raise
    event_id = run_with_retry(go)
    return event_detail(event_id)


@app.post("/api/events/{event_id}/cancel", dependencies=[Depends(require_admin)])
def cancel_event(event_id: int):
    def go():
        with db() as conn, conn.cursor() as cur:
            cur.execute("CALL sp_cancel_event(%s, @voided)", (event_id,))
            cur.execute("SELECT @voided AS bookings_voided")
            return cur.fetchone()
    result = run_with_retry(go)
    return {"event_id": event_id, "status": "CANCELLED", **result}


@app.get("/api/events/{event_id}/waitlist", dependencies=[Depends(require_admin)])
def event_waitlist(event_id: int):
    return fetch_all(
        """
        SELECT ub.booking_id, ub.tier_id, ub.tier_name, ub.queue_position,
               ub.quantity, ub.created_at, u.full_name, u.email
          FROM v_user_bookings ub
          JOIN users u ON u.user_id = ub.user_id
         WHERE ub.event_id = %s AND ub.status = 'WAITLISTED'
         ORDER BY ub.tier_id, ub.queue_position
        """,
        (event_id,),
    )


# =====================================================================
# Bookings
# =====================================================================
@app.post("/api/bookings", status_code=201)
def create_booking(body: BookingIn):
    """Delegates to sp_book_tickets: locks the tier, then confirms or queues."""
    def go():
        with db() as conn, conn.cursor() as cur:
            cur.execute("CALL sp_book_tickets(%s,%s,%s,@bid,@st)",
                        (body.user_id, body.tier_id, body.quantity))
            cur.execute("SELECT @bid AS booking_id, @st AS status")
            return cur.fetchone()
    result = run_with_retry(go)
    booking = fetch_one("SELECT * FROM v_user_bookings WHERE booking_id = %s",
                        (result["booking_id"],))
    booking["message"] = (
        "Booking confirmed!" if booking["status"] == "CONFIRMED"
        else f"Sold out for that quantity. You are #{booking['queue_position']} on the waitlist."
    )
    return booking


@app.post("/api/bookings/{booking_id}/cancel")
def cancel_booking(booking_id: int, body: CancelIn):
    """Delegates to sp_cancel_booking: frees seats and promotes the waitlist."""
    def go():
        with db() as conn, conn.cursor() as cur:
            cur.execute("CALL sp_cancel_booking(%s,%s,@promoted)", (booking_id, body.user_id))
            cur.execute("SELECT @promoted AS promoted")
            return cur.fetchone()
    result = run_with_retry(go)
    return {"booking_id": booking_id, "status": "CANCELLED",
            "waitlist_promoted": result["promoted"]}


@app.get("/api/bookings/{booking_id}/history")
def booking_history(booking_id: int, user_id: int):
    owner = fetch_one("SELECT user_id FROM bookings WHERE booking_id = %s", (booking_id,))
    if not owner:
        raise HTTPException(404, "Booking not found.")
    if owner["user_id"] != user_id:
        raise HTTPException(403, "This booking belongs to another user.")
    return fetch_all(
        "SELECT old_status, new_status, changed_at FROM booking_status_log "
        "WHERE booking_id = %s ORDER BY log_id", (booking_id,))


# =====================================================================
# Admin reports (aggregates, window functions - see sql/06_queries.sql)
# =====================================================================
@app.get("/api/admin/events", dependencies=[Depends(require_admin)])
def admin_events():
    return fetch_all("SELECT * FROM v_event_summary ORDER BY event_date DESC")


@app.get("/api/admin/stats", dependencies=[Depends(require_admin)])
def admin_stats():
    totals = fetch_one(
        """
        SELECT (SELECT COUNT(*) FROM users)  AS users,
               (SELECT COUNT(*) FROM events WHERE status='ACTIVE') AS active_events,
               COALESCE(SUM(CASE WHEN status='CONFIRMED' THEN quantity END), 0)     AS tickets_sold,
               COALESCE(SUM(CASE WHEN status='CONFIRMED' THEN total_amount END), 0) AS revenue,
               COALESCE(SUM(CASE WHEN status='WAITLISTED' THEN 1 END), 0)           AS waiting_bookings,
               COALESCE(SUM(CASE WHEN status='CANCELLED' THEN 1 END), 0)            AS cancelled_bookings
          FROM bookings
        """)
    top_events = fetch_all(
        "SELECT event_id, title, city, sold_tickets, total_tickets, revenue, waiting_bookings "
        "FROM v_event_summary WHERE status='ACTIVE' ORDER BY revenue DESC LIMIT 5")
    top_spenders = fetch_all(
        """
        SELECT RANK() OVER (ORDER BY SUM(b.total_amount) DESC) AS spender_rank,
               u.full_name, u.email,
               SUM(b.quantity)     AS tickets,
               SUM(b.total_amount) AS spent
          FROM bookings b JOIN users u ON u.user_id = b.user_id
         WHERE b.status = 'CONFIRMED'
         GROUP BY u.user_id, u.full_name, u.email
         ORDER BY spender_rank, u.full_name
         LIMIT 5
        """)
    tier_fill = fetch_all(
        """
        SELECT e.title, t.tier_name, t.total_quantity, t.sold_quantity,
               ROUND(100 * t.sold_quantity / t.total_quantity, 1) AS fill_pct,
               t.waiting_bookings
          FROM v_tier_availability t JOIN events e ON e.event_id = t.event_id
         WHERE e.status = 'ACTIVE'
         ORDER BY fill_pct DESC, t.waiting_bookings DESC
         LIMIT 8
        """)
    activity = fetch_all(
        """
        SELECT l.changed_at, l.booking_id, l.old_status, l.new_status,
               u.full_name, e.title AS event_title, t.tier_name, b.quantity
          FROM booking_status_log l
          JOIN bookings b      ON b.booking_id = l.booking_id
          JOIN users u         ON u.user_id    = b.user_id
          JOIN ticket_tiers t  ON t.tier_id    = b.tier_id
          JOIN events e        ON e.event_id   = t.event_id
         ORDER BY l.log_id DESC
         LIMIT 10
        """)
    return {"totals": totals, "top_events": top_events, "top_spenders": top_spenders,
            "tier_fill": tier_fill, "recent_activity": activity}


# =====================================================================
# Serve the website (must be registered LAST so /api/* wins)
# =====================================================================
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
