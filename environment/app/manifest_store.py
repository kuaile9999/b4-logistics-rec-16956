"""Manifest store & status FSM (baseline v1 — lacks validation & FSM)."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from .db import Database

ALLOWED_MANIFEST_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"in_transit", "cancelled"},
    "in_transit": {"completed", "stuck"},
    "stuck": {"in_transit", "cancelled"},
    "completed": set(),
    "cancelled": set(),
}


class ManifestStore:
    def __init__(self, db: Database) -> None:
        self.db = db

    def get_manifest(self, manifest_id: str) -> dict:
        with self.db.lock:
            row = self.db.conn.execute(
                "SELECT id, origin_hub, dest_hub, vehicle_id, weight_kg, parcel_count, status, updated_at_utc "
                "FROM manifests WHERE id = ?",
                (manifest_id,),
            ).fetchone()
        if row is None:
            raise ValueError(f"Unknown manifest: {manifest_id}")
        return dict(row)

    def list_manifests(self, status: str | None = None) -> list[dict]:
        with self.db.lock:
            if status is None:
                rows = self.db.conn.execute(
                    "SELECT id, origin_hub, dest_hub, vehicle_id, weight_kg, parcel_count, status, updated_at_utc "
                    "FROM manifests ORDER BY id"
                ).fetchall()
            else:
                rows = self.db.conn.execute(
                    "SELECT id, origin_hub, dest_hub, vehicle_id, weight_kg, parcel_count, status, updated_at_utc "
                    "FROM manifests WHERE status = ? ORDER BY id",
                    (status,),
                ).fetchall()
        return [dict(r) for r in rows]

    def create_manifest_v1(
        self,
        origin_hub: str,
        dest_hub: str,
        vehicle_id: str,
        weight_kg: int,
        parcel_count: int,
        manifest_id: str | None = None,
        updated_at: str | None = None,
    ) -> dict:
        # Baseline v1: skips positive weight/parcel validation & hub/vehicle checks
        mid = manifest_id or f"MAN-{uuid.uuid4().hex[:8].upper()}"
        ts = updated_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO manifests (id, origin_hub, dest_hub, vehicle_id, weight_kg, parcel_count, status, updated_at_utc) "
                "VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)",
                (mid, origin_hub, dest_hub, vehicle_id, int(weight_kg), int(parcel_count), ts),
            )
            conn.execute(
                "INSERT INTO parcel_ledger (manifest_id, expected_parcels, actual_parcels, status) VALUES (?, ?, ?, 'active')",
                (mid, int(parcel_count), int(parcel_count)),
            )
        return self.get_manifest(mid)

    def transition_manifest_status(
        self,
        manifest_id: str,
        new_status: str,
        updated_at: str | None = None,
    ) -> dict:
        raise NotImplementedError("Manifest FSM not implemented")
