"""SQLite persistence and workflow rules for the Field Operations demo."""

from __future__ import annotations

import sqlite3
from datetime import date, datetime
from pathlib import Path

import pandas as pd

FACTORY = (12.9716, 77.5946)  # Demo factory coordinates (Bengaluru).
ENGINEERS = [f"Engineer {i}" for i in range(1, 7)]
DEMO_OFFSETS = [(0.018, 0.022), (0.035, 0.014), (-0.012, 0.028), (0.025, -0.019), (-0.027, -0.021), (0.009, -0.033)]


class EngineerStore:
    def __init__(self, path: Path):
        self.path = str(path)
        with self._connect() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS engineers (
                name TEXT PRIMARY KEY, status TEXT NOT NULL, connectivity TEXT NOT NULL,
                lat REAL NOT NULL, lon REAL NOT NULL, customer TEXT NOT NULL DEFAULT '',
                last_seen TEXT, disconnected_at TEXT)""")
            conn.execute("""CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT, engineer TEXT NOT NULL,
                timestamp TEXT NOT NULL, event TEXT NOT NULL, customer TEXT NOT NULL DEFAULT '',
                latitude REAL, longitude REAL)""")
            count = conn.execute("SELECT COUNT(*) FROM engineers").fetchone()[0]
            if count == 0:
                for i, name in enumerate(ENGINEERS):
                    dlat, dlon = DEMO_OFFSETS[i]
                    status = "Service in progress" if i in (1, 2) else "Travelling"
                    connectivity = "Offline" if i == 4 else "Online"
                    conn.execute("INSERT INTO engineers(name,status,connectivity,lat,lon,customer) VALUES(?,?,?,?,?,?)",
                                 (name, status, connectivity, FACTORY[0] + dlat, FACTORY[1] + dlon, f"Customer {chr(65+i)}" if status.startswith("Service") else ""))

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def engineer_names(self) -> list[str]:
        with self._connect() as conn:
            return [r[0] for r in conn.execute("SELECT name FROM engineers ORDER BY name")]

    def engineer(self, name: str) -> dict:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM engineers WHERE name=?", (name,)).fetchone()
            return dict(row)

    def engineers(self) -> list[dict]:
        with self._connect() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM engineers ORDER BY name")]

    def record_event(self, name: str, event: str, lat: float, lon: float, customer: str = "") -> None:
        now = datetime.now().astimezone()
        timestamp = now.isoformat(timespec="seconds")
        with self._connect() as conn:
            engineer = conn.execute("SELECT * FROM engineers WHERE name=?", (name,)).fetchone()
            if engineer is None:
                raise ValueError(f"Unknown engineer: {name}")
            status, connectivity = engineer["status"], engineer["connectivity"]
            existing_customer = engineer["customer"]
            disconnected_at = engineer["disconnected_at"]
            final_customer = existing_customer
            if event == "Start travel":
                status, final_customer = "Travelling", ""
            elif event == "Reached customer":
                status, final_customer = "Service in progress", customer or "Customer"
            elif event == "Stop service":
                status, final_customer = "Travelling", ""
            elif event == "Connectivity lost":
                connectivity, disconnected_at = "Offline", timestamp
            elif event == "Connectivity restored":
                connectivity, disconnected_at = "Online", None
            conn.execute("INSERT INTO events(engineer,timestamp,event,customer,latitude,longitude) VALUES(?,?,?,?,?,?)",
                         (name, timestamp, event, customer or final_customer, lat, lon))
            if event == "Connectivity restored" and engineer["disconnected_at"]:
                started = datetime.fromisoformat(engineer["disconnected_at"])
                elapsed = max(0, int((now - started).total_seconds() // 60))
                message = f"{name} is back online. Disconnected time: {started.astimezone().strftime('%I:%M %p')}; reconnected: {now.strftime('%I:%M %p')}; offline: {elapsed} minutes."
                conn.execute("INSERT INTO events(engineer,timestamp,event,customer,latitude,longitude) VALUES(?,?,?,?,?,?)",
                             (name, timestamp, message, "", lat, lon))
            conn.execute("UPDATE engineers SET status=?,connectivity=?,lat=?,lon=?,customer=?,last_seen=?,disconnected_at=? WHERE name=?",
                         (status, connectivity, lat, lon, final_customer, timestamp, disconnected_at, name))

    def events(self, engineer: str | None = None, day: date | None = None, limit: int = 100) -> pd.DataFrame:
        query = "SELECT timestamp, engineer, event, customer, latitude, longitude FROM events"
        clauses: list[str] = []
        params: list[object] = []
        if engineer:
            clauses.append("engineer=?")
            params.append(engineer)
        if day:
            clauses.append("substr(timestamp,1,10)=?")
            params.append(day.isoformat())
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY timestamp DESC, id DESC LIMIT ?"
        params.append(limit)
        with self._connect() as conn:
            return pd.read_sql_query(query, conn, params=params)
