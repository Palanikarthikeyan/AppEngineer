"""Small authenticated API shared by the Android tracker and Streamlit dashboard.

Set ENGINEER_TOKENS to a JSON object of engineer_id -> unique token, plus
MANAGER_API_TOKEN. For a hosted deployment, point FIELD_DB at persistent storage.
"""

from __future__ import annotations

import hmac
import json
import math
import os
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

app = FastAPI(title="Field Operations API", version="1.0.0")
ENGINEERS = [f"engineer_{i}" for i in range(1, 7)]
DB_PATH = Path(os.environ.get("FIELD_DB", "field_ops_api.db"))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)


def db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db() -> None:
    with db() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS state (
            engineer TEXT PRIMARY KEY, status TEXT NOT NULL DEFAULT 'Not started',
            customer TEXT NOT NULL DEFAULT '', latitude REAL, longitude REAL,
            accuracy REAL, heading REAL, speed REAL, last_seen TEXT)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS locations (
            sample_id TEXT PRIMARY KEY, engineer TEXT NOT NULL, recorded_at TEXT NOT NULL,
            latitude REAL NOT NULL, longitude REAL NOT NULL, accuracy REAL, heading REAL, speed REAL)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, engineer TEXT NOT NULL,
            recorded_at TEXT NOT NULL, event TEXT NOT NULL, customer TEXT NOT NULL DEFAULT '',
            latitude REAL, longitude REAL, details TEXT NOT NULL DEFAULT '')""")
        for engineer in ENGINEERS:
            conn.execute("INSERT OR IGNORE INTO state(engineer) VALUES(?)", (engineer,))


init_db()


def engineer_id(x_engineer_token: Annotated[str | None, Header()] = None) -> str:
    try:
        allowed = json.loads(os.environ.get("ENGINEER_TOKENS", "{}"))
    except json.JSONDecodeError as exc:
        raise HTTPException(500, "ENGINEER_TOKENS must be valid JSON") from exc
    for engineer, token in allowed.items():
        if token and x_engineer_token and hmac.compare_digest(str(token), x_engineer_token):
            return engineer
    raise HTTPException(401, "Invalid engineer token")


def manager_auth(x_manager_token: Annotated[str | None, Header()] = None) -> None:
    expected = os.environ.get("MANAGER_API_TOKEN", "")
    if not expected or not x_manager_token or not hmac.compare_digest(expected, x_manager_token):
        raise HTTPException(401, "Invalid manager token")


class GPSPoint(BaseModel):
    sample_id: str = Field(min_length=8, max_length=100)
    recorded_at: datetime
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    accuracy: float | None = Field(default=None, ge=0)
    heading: float | None = None
    speed: float | None = Field(default=None, ge=0)


class EngineerEvent(BaseModel):
    recorded_at: datetime
    event: str = Field(min_length=1, max_length=80)
    customer: str = Field(default="", max_length=200)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    details: str = Field(default="", max_length=500)


def stamp(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


@app.get("/health")
def health() -> dict:
    return {"ok": True}


@app.post("/v1/locations")
def add_location(point: GPSPoint, engineer: str = Depends(engineer_id)) -> dict:
    if engineer not in ENGINEERS:
        raise HTTPException(403, "Unknown engineer")
    recorded = stamp(point.recorded_at)
    with db() as conn:
        conn.execute("INSERT OR IGNORE INTO locations VALUES(?,?,?,?,?,?,?,?)",
                     (point.sample_id, engineer, recorded, point.latitude, point.longitude, point.accuracy, point.heading, point.speed))
        conn.execute("UPDATE state SET latitude=?,longitude=?,accuracy=?,heading=?,speed=?,last_seen=? WHERE engineer=?",
                     (point.latitude, point.longitude, point.accuracy, point.heading, point.speed, recorded, engineer))
    return {"ok": True, "sample_id": point.sample_id}


@app.post("/v1/events")
def add_event(event: EngineerEvent, engineer: str = Depends(engineer_id)) -> dict:
    if engineer not in ENGINEERS:
        raise HTTPException(403, "Unknown engineer")
    recorded = stamp(event.recorded_at)
    status = None
    if event.event == "Journey started":
        status = "Travelling"
    elif event.event == "Reached customer":
        status = "Service in progress"
    elif event.event == "Service completed":
        status = "Travelling"
    elif event.event == "Shift ended":
        status = "Shift ended"
    with db() as conn:
        conn.execute("INSERT INTO events(engineer,recorded_at,event,customer,latitude,longitude,details) VALUES(?,?,?,?,?,?,?)",
                     (engineer, recorded, event.event, event.customer, event.latitude, event.longitude, event.details))
        if status:
            conn.execute("UPDATE state SET status=?,customer=? WHERE engineer=?",
                         (status, event.customer if status == "Service in progress" else "", engineer))
    return {"ok": True}


@app.get("/v1/manager/engineers", dependencies=[Depends(manager_auth)])
def manager_engineers() -> list[dict]:
    with db() as conn:
        rows = [dict(row) for row in conn.execute("""SELECT s.*,
            (SELECT e.recorded_at FROM events e WHERE e.engineer=s.engineer AND e.event='Connectivity lost' ORDER BY e.id DESC LIMIT 1) AS disconnected_at
            FROM state s ORDER BY s.engineer""")]
    now = datetime.now(timezone.utc)
    for row in rows:
        seen = datetime.fromisoformat(row["last_seen"]) if row["last_seen"] else None
        age = int((now - seen).total_seconds()) if seen else None
        row["connectivity"] = "Online" if age is not None and age <= 120 else "Offline"
        row["seconds_since_update"] = age
        disconnected = datetime.fromisoformat(row["disconnected_at"]) if row["disconnected_at"] else seen
        if disconnected and seen and disconnected < seen:
            disconnected = seen
        row["offline_minutes"] = max(0, int((now - disconnected).total_seconds() // 60)) if row["connectivity"] == "Offline" and disconnected else None
    return rows


@app.get("/v1/manager/history/{engineer}", dependencies=[Depends(manager_auth)])
def manager_history(engineer: str, day: date) -> dict:
    if engineer not in ENGINEERS:
        raise HTTPException(404, "Unknown engineer")
    prefix = day.isoformat() + "%"
    with db() as conn:
        points = [dict(r) for r in conn.execute("SELECT recorded_at,latitude,longitude,accuracy,heading,speed FROM locations WHERE engineer=? AND recorded_at LIKE ? ORDER BY recorded_at", (engineer, prefix))]
        events = [dict(r) for r in conn.execute("SELECT recorded_at,event,customer,latitude,longitude,details FROM events WHERE engineer=? AND recorded_at LIKE ? ORDER BY recorded_at", (engineer, prefix))]
    distance_km = 0.0
    for previous, current in zip(points, points[1:]):
        lat1, lon1 = math.radians(previous["latitude"]), math.radians(previous["longitude"])
        lat2, lon2 = math.radians(current["latitude"]), math.radians(current["longitude"])
        dlat, dlon = lat2 - lat1, lon2 - lon1
        hav = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
        distance_km += 6371.0 * 2 * math.asin(math.sqrt(min(1.0, hav)))
    journey_start = None
    journey_end = None
    service_start = None
    service_seconds = 0.0
    now = datetime.now(timezone.utc)
    for event in events:
        occurred = datetime.fromisoformat(event["recorded_at"])
        if event["event"] == "Journey started" and journey_start is None:
            journey_start = occurred
        elif event["event"] == "Reached customer":
            service_start = occurred
        elif event["event"] == "Service completed" and service_start:
            service_seconds += max(0.0, (occurred - service_start).total_seconds())
            service_start = None
        elif event["event"] == "Shift ended":
            journey_end = occurred
    if service_start:
        service_seconds += max(0.0, (now - service_start).total_seconds())
    if journey_start and journey_end is None:
        journey_end = now
    journey_seconds = max(0.0, (journey_end - journey_start).total_seconds()) if journey_start and journey_end else 0.0
    service_minutes = round(service_seconds / 60, 1)
    travel_minutes = round(max(0.0, journey_seconds - service_seconds) / 60, 1)
    return {"engineer": engineer, "day": day.isoformat(), "locations": points, "events": events,
            "distance_km": round(distance_km, 2), "travel_minutes": travel_minutes, "service_minutes": service_minutes}


@app.get("/v1/manager/events", dependencies=[Depends(manager_auth)])
def manager_events(limit: int = 30) -> list[dict]:
    with db() as conn:
        return [dict(r) for r in conn.execute("SELECT id,recorded_at,engineer,event,customer,details FROM events ORDER BY id DESC LIMIT ?", (min(max(limit, 1), 200),))]
