"""Manifest store & strict status FSM (reference)."""
from __future__ import annotations

import uuid

from .db import Database, is_strict_int, normalize_utc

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
        if not is_strict_int(weight_kg) or weight_kg <= 0:
            raise ValueError("weight_kg must be a positive integer")
        if not is_strict_int(parcel_count) or parcel_count <= 0:
            raise ValueError("parcel_count must be a positive integer")
        ts = normalize_utc(updated_at)
        mid = manifest_id or f"MAN-{uuid.uuid4().hex[:8].upper()}"
        with self.db.transaction() as conn:
            for hid in (origin_hub, dest_hub):
                if conn.execute("SELECT 1 FROM hubs WHERE id = ?", (hid,)).fetchone() is None:
                    raise ValueError(f"Unknown hub: {hid}")
            if conn.execute("SELECT 1 FROM vehicles WHERE id = ?", (vehicle_id,)).fetchone() is None:
                raise ValueError(f"Unknown vehicle: {vehicle_id}")
            conn.execute(
                "INSERT INTO manifests (id, origin_hub, dest_hub, vehicle_id, weight_kg, parcel_count, status, updated_at_utc) "
                "VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)",
                (mid, origin_hub, dest_hub, vehicle_id, weight_kg, parcel_count, ts),
            )
            conn.execute(
                "INSERT INTO parcel_ledger (manifest_id, expected_parcels, actual_parcels, status) VALUES (?, ?, ?, 'active')",
                (mid, parcel_count, parcel_count),
            )
        return self.get_manifest(mid)

    def transition_manifest_status(
        self,
        manifest_id: str,
        new_status: str,
        updated_at: str | None = None,
    ) -> dict:
        ts = normalize_utc(updated_at)
        with self.db.transaction() as conn:
            row = conn.execute("SELECT status FROM manifests WHERE id = ?", (manifest_id,)).fetchone()
            if row is None:
                raise ValueError(f"Unknown manifest: {manifest_id}")
            cur = row["status"]
            if new_status not in ALLOWED_MANIFEST_TRANSITIONS.get(cur, set()):
                raise ValueError(f"Invalid manifest transition: {cur} -> {new_status}")
            conn.execute(
                "UPDATE manifests SET status = ?, updated_at_utc = ? WHERE id = ?",
                (new_status, ts, manifest_id),
            )
            if new_status == "cancelled":
                conn.execute("UPDATE parcel_ledger SET status = 'cancelled' WHERE manifest_id = ?", (manifest_id,))
        return self.get_manifest(manifest_id)
