"""SQLite database helper for RouteRecover (baseline v1)."""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from typing import Iterator

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS hubs (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS vehicles (
    id TEXT PRIMARY KEY,
    capacity_kg INTEGER NOT NULL,
    reserved_kg INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS manifests (
    id TEXT PRIMARY KEY,
    origin_hub TEXT NOT NULL,
    dest_hub TEXT NOT NULL,
    vehicle_id TEXT NOT NULL,
    weight_kg INTEGER NOT NULL,
    parcel_count INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    updated_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS capacity_locks (
    id TEXT PRIMARY KEY,
    vehicle_id TEXT NOT NULL,
    manifest_id TEXT NOT NULL,
    weight_kg INTEGER NOT NULL,
    lease_expires_at_utc TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active'
);

CREATE TABLE IF NOT EXISTS parcel_ledger (
    manifest_id TEXT PRIMARY KEY,
    expected_parcels INTEGER NOT NULL,
    actual_parcels INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'active'
);

CREATE TABLE IF NOT EXISTS dlq_events (
    seq INTEGER PRIMARY KEY,
    stream_name TEXT NOT NULL DEFAULT 'main',
    idempotency_key TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS processed_events (
    idempotency_key TEXT PRIMARY KEY,
    processed_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS replay_checkpoints (
    stream_name TEXT PRIMARY KEY,
    last_seq INTEGER NOT NULL DEFAULT 0,
    updated_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_events (
    seq INTEGER PRIMARY KEY,
    prev_hash TEXT NOT NULL,
    entry_hash TEXT NOT NULL,
    event_type TEXT NOT NULL,
    actor TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at_utc TEXT NOT NULL
);
"""


class Database:
    """Thread-safe SQLite wrapper using WAL and BEGIN IMMEDIATE transactions."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL;")
            self.conn.execute("PRAGMA foreign_keys=ON;")
            self.conn.execute("PRAGMA busy_timeout=5000;")
            self.conn.executescript(SCHEMA_SQL)

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self.lock:
            self.conn.execute("BEGIN IMMEDIATE;")
            try:
                yield self.conn
                self.conn.execute("COMMIT;")
            except BaseException:
                self.conn.execute("ROLLBACK;")
                raise

    def close(self) -> None:
        with self.lock:
            self.conn.close()
