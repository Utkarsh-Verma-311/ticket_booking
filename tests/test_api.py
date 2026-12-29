"""End-to-end tests of the HTTP API (FastAPI TestClient + the real database)."""
import os
import uuid
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("ADMIN_KEY", "testkey")

from backend.main import app, ADMIN_KEY  # noqa: E402

client = TestClient(app)
ADMIN = {"X-Admin-Key": ADMIN_KEY}


def future(days=10):
    return (datetime.now() + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")


def new_user():
    tag = uuid.uuid4().hex[:10]
    r = client.post("/api/users", json={"full_name": f"Api User {tag}", "email": f"{tag}@example.com"})
    assert r.status_code == 201, r.text
    return r.json()


def new_event(seats=4, capacity=1000):
    tag = uuid.uuid4().hex[:8]
    v = client.post("/api/venues", headers=ADMIN, json={
        "name": f"Api Venue {tag}", "city": "Apitown", "capacity": capacity})
    assert v.status_code == 201, v.text
    e = client.post("/api/events", headers=ADMIN, json={
        "venue_id": v.json()["venue_id"], "title": f"Api Event {tag}",
        "event_date": future(), "tiers": [{"tier_name": "General", "price": 100, "total_quantity": seats}]})
    assert e.status_code == 201, e.text
    return e.json()


def test_health():
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_register_lookup_and_validation():
    u = new_user()
    assert client.get("/api/users/lookup", params={"email": u["email"].upper()}).json()["user_id"] == u["user_id"]
    dup = client.post("/api/users", json={"full_name": "Someone", "email": u["email"]})
    assert dup.status_code == 409
    assert client.post("/api/users", json={"full_name": "X", "email": "nope"}).status_code == 422
    assert client.post("/api/users", json={"full_name": "Ok Name", "email": "a@b.co", "phone": "abc"}).status_code == 422
    assert client.get("/api/users/lookup", params={"email": "nobody@example.com"}).status_code == 404


def test_admin_endpoints_need_key():
    assert client.get("/api/admin/stats").status_code == 401
    assert client.get("/api/admin/stats", headers={"X-Admin-Key": "wrong"}).status_code == 401
    assert client.post("/api/venues", json={"name": "x", "city": "y", "capacity": 1}).status_code == 401
    r = client.get("/api/admin/stats", headers=ADMIN)
    assert r.status_code == 200
    assert {"totals", "top_events", "top_spenders", "tier_fill", "recent_activity"} <= set(r.json())


def test_full_booking_and_waitlist_flow():
    ev = new_event(seats=4)
    tier = ev["tiers"][0]["tier_id"]
    a, b, c = new_user(), new_user(), new_user()

    r1 = client.post("/api/bookings", json={"user_id": a["user_id"], "tier_id": tier, "quantity": 4})
    assert r1.status_code == 201 and r1.json()["status"] == "CONFIRMED"

    r2 = client.post("/api/bookings", json={"user_id": b["user_id"], "tier_id": tier, "quantity": 2})
    assert r2.json()["status"] == "WAITLISTED" and r2.json()["queue_position"] == 1
    r3 = client.post("/api/bookings", json={"user_id": c["user_id"], "tier_id": tier, "quantity": 1})
    assert r3.json()["queue_position"] == 2

    detail = client.get(f"/api/events/{ev['event_id']}").json()
    assert detail["tiers"][0]["available_quantity"] == 0
    assert detail["tiers"][0]["waiting_bookings"] == 2

    wl = client.get(f"/api/events/{ev['event_id']}/waitlist", headers=ADMIN).json()
    assert [w["queue_position"] for w in wl] == [1, 2]

    # wrong owner / right owner
    bid = r1.json()["booking_id"]
    assert client.post(f"/api/bookings/{bid}/cancel", json={"user_id": b["user_id"]}).status_code == 403
    done = client.post(f"/api/bookings/{bid}/cancel", json={"user_id": a["user_id"]})
    assert done.status_code == 200 and done.json()["waitlist_promoted"] == 2
    assert client.post(f"/api/bookings/{bid}/cancel", json={"user_id": a["user_id"]}).status_code == 409

    mine = client.get(f"/api/users/{b['user_id']}/bookings").json()
    assert mine[0]["status"] == "CONFIRMED" and mine[0]["queue_position"] is None
    hist = client.get(f"/api/bookings/{r2.json()['booking_id']}/history", params={"user_id": b["user_id"]}).json()
    assert [h["new_status"] for h in hist] == ["WAITLISTED", "CONFIRMED"]
    assert client.get(f"/api/bookings/{r2.json()['booking_id']}/history",
                      params={"user_id": a["user_id"]}).status_code == 403


def test_booking_validation_errors():
    ev = new_event(seats=5)
    tier = ev["tiers"][0]["tier_id"]
    u = new_user()
    assert client.post("/api/bookings", json={"user_id": u["user_id"], "tier_id": tier, "quantity": 7}).status_code == 422
    assert client.post("/api/bookings", json={"user_id": u["user_id"], "tier_id": tier, "quantity": 0}).status_code == 422
    assert client.post("/api/bookings", json={"user_id": u["user_id"], "tier_id": 99999999, "quantity": 1}).status_code == 404
    assert client.post("/api/bookings", json={"user_id": 99999999, "tier_id": tier, "quantity": 1}).status_code == 404
    assert client.get("/api/users/99999999/bookings").status_code == 404
    assert client.get("/api/events/99999999").status_code == 404


def test_create_event_is_atomic_and_validated():
    tag = uuid.uuid4().hex[:8]
    v = client.post("/api/venues", headers=ADMIN, json={"name": f"Small {tag}", "city": "Apitown", "capacity": 100}).json()
    # second tier busts the capacity -> whole event must roll back
    bad = client.post("/api/events", headers=ADMIN, json={
        "venue_id": v["venue_id"], "title": f"Atomic {tag}", "event_date": future(),
        "tiers": [{"tier_name": "A", "price": 10, "total_quantity": 60},
                  {"tier_name": "B", "price": 20, "total_quantity": 60}]})
    assert bad.status_code == 400 and "capacity" in bad.json()["detail"]
    titles = [e["title"] for e in client.get("/api/admin/events", headers=ADMIN).json()]
    assert f"Atomic {tag}" not in titles

    past = client.post("/api/events", headers=ADMIN, json={
        "venue_id": v["venue_id"], "title": "Past", "event_date": "2020-01-01T10:00:00",
        "tiers": [{"tier_name": "A", "price": 1, "total_quantity": 1}]})
    assert past.status_code == 422
    dup = client.post("/api/events", headers=ADMIN, json={
        "venue_id": v["venue_id"], "title": f"Dup {tag}", "event_date": future(),
        "tiers": [{"tier_name": "A", "price": 1, "total_quantity": 1},
                  {"tier_name": "A", "price": 2, "total_quantity": 1}]})
    assert dup.status_code == 409


def test_cancel_event_and_browse_list():
    ev = new_event(seats=3)
    tier = ev["tiers"][0]["tier_id"]
    u = new_user()
    client.post("/api/bookings", json={"user_id": u["user_id"], "tier_id": tier, "quantity": 2})
    assert ev["event_id"] in [e["event_id"] for e in client.get("/api/events", params={"city": "Apitown"}).json()]

    r = client.post(f"/api/events/{ev['event_id']}/cancel", headers=ADMIN)
    assert r.status_code == 200 and r.json()["bookings_voided"] == 1
    assert ev["event_id"] not in [e["event_id"] for e in client.get("/api/events").json()]
    assert client.post("/api/bookings", json={"user_id": u["user_id"], "tier_id": tier, "quantity": 1}).status_code == 409
    assert client.post(f"/api/events/{ev['event_id']}/cancel", headers=ADMIN).status_code == 409


def test_search_filter():
    ev = new_event()
    word = ev["title"].split()[-1]
    found = client.get("/api/events", params={"q": word}).json()
    assert [e["event_id"] for e in found] == [ev["event_id"]]
    assert "Apitown" in client.get("/api/cities").json()
