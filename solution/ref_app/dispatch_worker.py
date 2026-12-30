"""Dispatch worker: UTC capacity leases, orphan lock reclamation & stuck recovery (reference)."""
from __future__ import annotations

import uuid
from datetime import timedelta

from .db import Database, is_strict_int, normalize_utc, parse_utc_dt
from .manifest_store import ManifestStore


class DispatchWorker:
    def __init__(self, db: Database, manifests: ManifestStore) -> None:
        self.db = db
        self.manifests = manifests

    def acquire_lock(
        self,
        vehicle_id: str,
        manifest_id: str,
        weight_kg: int,
        lease_expires_at: str,
        lock_id: str | None = None,
    ) -> dict:
        if not is_strict_int(weight_kg) or weight_kg <= 0:
            raise ValueError("weight_kg must be a positive integer")
        exp_utc = normalize_utc(lease_expires_at)
        lid = lock_id or f"LOCK-{uuid.uuid4().hex[:8].upper()}"
        with self.db.transaction() as conn:
            vrow = conn.execute("SELECT capacity_kg, reserved_kg FROM vehicles WHERE id = ?", (vehicle_id,)).fetchone()
            if vrow is None:
                raise ValueError(f"Unknown vehicle: {vehicle_id}")
            if conn.execute("SELECT 1 FROM manifests WHERE id = ?", (manifest_id,)).fetchone() is None:
                raise ValueError(f"Unknown manifest: {manifest_id}")
            if int(vrow["reserved_kg"]) + weight_kg > int(vrow["capacity_kg"]):
                raise ValueError(f"Insufficient capacity on {vehicle_id}")
            conn.execute(
                "INSERT INTO capacity_locks (id, vehicle_id, manifest_id, weight_kg, lease_expires_at_utc, status) "
                "VALUES (?, ?, ?, ?, ?, 'active')",
                (lid, vehicle_id, manifest_id, weight_kg, exp_utc),
            )
            conn.execute(
                "UPDATE vehicles SET reserved_kg = reserved_kg + ? WHERE id = ?",
                (weight_kg, vehicle_id),
            )
        return {
            "id": lid,
            "vehicle_id": vehicle_id,
            "manifest_id": manifest_id,
            "weight_kg": weight_kg,
            "lease_expires_at_utc": exp_utc,
            "status": "active",
        }

    def reclaim_expired_locks(self, as_of: str) -> dict:
        as_of_utc = normalize_utc(as_of)
        reclaimed_ids: list[str] = []
        released_weight = 0
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT id, vehicle_id, weight_kg FROM capacity_locks "
                "WHERE status = 'active' AND lease_expires_at_utc <= ? ORDER BY id",
                (as_of_utc,),
            ).fetchall()
            for r in rows:
                conn.execute("UPDATE capacity_locks SET status = 'released' WHERE id = ?", (r["id"],))
                conn.execute(
                    "UPDATE vehicles SET reserved_kg = MAX(0, reserved_kg - ?) WHERE id = ?",
                    (int(r["weight_kg"]), r["vehicle_id"]),
                )
                reclaimed_ids.append(r["id"])
                released_weight += int(r["weight_kg"])
        return {
            "reclaimed_ids": reclaimed_ids,
            "released_weight_kg": released_weight,
            "count": len(reclaimed_ids),
        }

    def recover_stuck_manifests(self, as_of: str, stale_after_minutes: int = 120) -> dict:
        if not is_strict_int(stale_after_minutes) or stale_after_minutes < 0:
            raise ValueError("stale_after_minutes must be a non-negative integer")
        as_of_dt = parse_utc_dt(as_of)
        as_of_utc = as_of_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        cutoff_utc = (as_of_dt - timedelta(minutes=stale_after_minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")
        recovered_ids: list[str] = []
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT id FROM manifests WHERE status = 'in_transit' AND updated_at_utc <= ? ORDER BY id",
                (cutoff_utc,),
            ).fetchall()
            for r in rows:
                self.manifests.transition_manifest_status(r["id"], "stuck", updated_at=as_of_utc)
                recovered_ids.append(r["id"])
        return {
            "recovered_ids": recovered_ids,
            "count": len(recovered_ids),
        }
