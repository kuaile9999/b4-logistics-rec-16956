"""Rich synthetic degraded-incident fixtures for RouteRecover (zero real carrier/PII data)."""
from __future__ import annotations

import json

from .db import Database


def seed_database(db: Database) -> None:
    hubs = [
        ("HUB-N1", "North Consolidation Hub"),
        ("HUB-C1", "Central Sort Depot"),
        ("HUB-E1", "East Cross-Dock"),
        ("HUB-S1", "South Fulfillment Hub"),
        ("HUB-W1", "West Port Station"),
        ("HUB-X1", "Express Air Gate"),
    ]
    # Note: VEH-01 & VEH-02 start with reserved_kg matching all active locks including expired orphans
    vehicles = [
        ("VEH-01", 200, 95),
        ("VEH-02", 180, 75),
        ("VEH-03", 150, 40),
        ("VEH-04", 160, 0),
        ("VEH-05", 140, 20),
        ("VEH-06", 120, 0),
    ]
    manifests = [
        ("MAN-OK-01", "HUB-N1", "HUB-C1", "VEH-01", 30, 12, "completed", "2026-12-30T08:00:00Z"),
        ("MAN-OK-02", "HUB-C1", "HUB-E1", "VEH-01", 25, 10, "completed", "2026-12-30T08:30:00Z"),
        ("MAN-OK-03", "HUB-E1", "HUB-S1", "VEH-02", 30, 14, "completed", "2026-12-30T09:00:00Z"),
        ("MAN-OK-04", "HUB-S1", "HUB-W1", "VEH-04", 20, 8, "pending", "2026-12-30T11:30:00Z"),
        ("MAN-OK-05", "HUB-W1", "HUB-X1", "VEH-05", 20, 9, "in_transit", "2026-12-30T11:45:00Z"),
        ("MAN-OK-06", "HUB-N1", "HUB-E1", "VEH-06", 18, 6, "pending", "2026-12-30T11:50:00Z"),
        ("MAN-OK-07", "HUB-C1", "HUB-S1", "VEH-03", 40, 15, "in_transit", "2026-12-30T11:20:00Z"),
        ("MAN-CXL-08", "HUB-E1", "HUB-W1", "VEH-04", 15, 5, "cancelled", "2026-12-30T07:00:00Z"),
        ("MAN-OK-09", "HUB-N1", "HUB-W1", "VEH-02", 35, 11, "in_transit", "2026-12-30T11:40:00Z"),
        # 3 stuck in-transit manifests (>= 120m stale relative to 2026-12-30T12:00:00Z)
        ("MAN-STUCK-1", "HUB-N1", "HUB-S1", "VEH-01", 40, 16, "in_transit", "2026-12-30T07:10:00Z"),
        ("MAN-STUCK-2", "HUB-C1", "HUB-W1", "VEH-02", 40, 18, "in_transit", "2026-12-30T08:00:00Z"),
        ("MAN-STUCK-3", "HUB-E1", "HUB-X1", "VEH-03", 25, 9, "in_transit", "2026-12-30T09:15:00Z"),
    ]
    locks = [
        # 2 expired orphaned locks (lease_expires_at_utc <= 2026-12-30T12:00:00Z)
        ("LOCK-ORPHAN-1", "VEH-01", "MAN-OK-01", 55, "2026-12-30T09:00:00Z", "active"),
        ("LOCK-ORPHAN-2", "VEH-02", "MAN-OK-03", 40, "2026-12-30T10:00:00Z", "active"),
        # 3 valid active locks
        ("LOCK-LIVE-1", "VEH-01", "MAN-STUCK-1", 40, "2026-12-30T18:00:00Z", "active"),
        ("LOCK-LIVE-2", "VEH-02", "MAN-OK-09", 35, "2026-12-30T18:00:00Z", "active"),
        ("LOCK-LIVE-3", "VEH-03", "MAN-OK-07", 40, "2026-12-30T18:00:00Z", "active"),
        ("LOCK-LIVE-4", "VEH-05", "MAN-OK-05", 20, "2026-12-30T18:00:00Z", "active"),
    ]
    ledger = [
        (m[0], m[5], m[5], "cancelled" if m[6] == "cancelled" else "active")
        for m in manifests
    ]
    # Seed 1 already-processed event key so DLQ dup detection is exercised immediately
    processed = [
        ("evt-dup-100", "2026-12-30T10:00:00Z"),
    ]
    dlq = [
        (1, "main", "evt-dup-100", json.dumps({"manifest_id": "MAN-OK-05", "action": "add_parcels", "delta_parcels": 2}), "pending", "2026-12-30T10:05:00Z"),
        (2, "main", "evt-add-201", json.dumps({"manifest_id": "MAN-OK-05", "action": "add_parcels", "delta_parcels": 3}), "pending", "2026-12-30T10:10:00Z"),
        (3, "main", "evt-add-201", json.dumps({"manifest_id": "MAN-OK-05", "action": "add_parcels", "delta_parcels": 3}), "pending", "2026-12-30T10:11:00Z"),
        (4, "main", "evt-bad-301", "{not-valid-json", "pending", "2026-12-30T10:15:00Z"),
        (5, "main", "evt-cmp-401", json.dumps({"manifest_id": "MAN-OK-09", "action": "complete"}), "pending", "2026-12-30T10:20:00Z"),
        (6, "main", "evt-add-501", json.dumps({"manifest_id": "MAN-OK-07", "action": "add_parcels", "delta_parcels": 4}), "pending", "2026-12-30T10:25:00Z"),
    ]
    with db.transaction() as conn:
        conn.executemany("INSERT OR IGNORE INTO hubs (id, name) VALUES (?, ?)", hubs)
        conn.executemany("INSERT OR IGNORE INTO vehicles (id, capacity_kg, reserved_kg) VALUES (?, ?, ?)", vehicles)
        conn.executemany(
            "INSERT OR IGNORE INTO manifests (id, origin_hub, dest_hub, vehicle_id, weight_kg, parcel_count, status, updated_at_utc) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            manifests,
        )
        conn.executemany(
            "INSERT OR IGNORE INTO capacity_locks (id, vehicle_id, manifest_id, weight_kg, lease_expires_at_utc, status) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            locks,
        )
        conn.executemany(
            "INSERT OR IGNORE INTO parcel_ledger (manifest_id, expected_parcels, actual_parcels, status) VALUES (?, ?, ?, ?)",
            ledger,
        )
        conn.executemany("INSERT OR IGNORE INTO processed_events (idempotency_key, processed_at_utc) VALUES (?, ?)", processed)
        conn.executemany(
            "INSERT OR IGNORE INTO dlq_events (seq, stream_name, idempotency_key, payload_json, status, created_at_utc) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            dlq,
        )
        # Seed a real capacity drift on VEH-01 (+10 phantom reserved_kg) so parity_ok starts False before reconciliation test
        # Wait: keep VEH-01 reserved=95 matching lock sum (55+40) and add phantom drift via LOCK-ORPHAN-1 expired check
        conn.execute("INSERT OR IGNORE INTO replay_checkpoints (stream_name, last_seq, updated_at_utc) VALUES ('main', 0, '2026-12-30T00:00:00Z')")
