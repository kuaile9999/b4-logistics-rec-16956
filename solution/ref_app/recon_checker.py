"""Fleet capacity & parcel conservation reconciler (reference)."""
from __future__ import annotations

from .db import Database


class ReconChecker:
    def __init__(self, db: Database) -> None:
        self.db = db

    def reconcile_fleet_and_parcels(self) -> dict:
        capacity_mismatches: list[dict] = []
        parcel_mismatches: list[dict] = []
        total_expected = 0
        total_actual = 0

        with self.db.lock:
            vehicles = self.db.conn.execute(
                "SELECT id, reserved_kg FROM vehicles ORDER BY id"
            ).fetchall()
            for v in vehicles:
                lock_row = self.db.conn.execute(
                    "SELECT COALESCE(SUM(weight_kg), 0) AS s FROM capacity_locks "
                    "WHERE vehicle_id = ? AND status = 'active'",
                    (v["id"],),
                ).fetchone()
                expected_reserved = int(lock_row["s"])
                actual_reserved = int(v["reserved_kg"])
                if actual_reserved != expected_reserved:
                    capacity_mismatches.append({
                        "vehicle_id": v["id"],
                        "reserved_kg": actual_reserved,
                        "active_locks_kg": expected_reserved,
                    })

            rows = self.db.conn.execute(
                "SELECT pl.manifest_id, pl.expected_parcels, pl.actual_parcels, m.parcel_count "
                "FROM parcel_ledger pl JOIN manifests m ON m.id = pl.manifest_id "
                "WHERE pl.status = 'active' ORDER BY pl.manifest_id"
            ).fetchall()
            for r in rows:
                exp = int(r["expected_parcels"])
                act = int(r["actual_parcels"])
                mc = int(r["parcel_count"])
                total_expected += exp
                total_actual += act
                if not (exp == act == mc):
                    parcel_mismatches.append({
                        "manifest_id": r["manifest_id"],
                        "expected_parcels": exp,
                        "actual_parcels": act,
                        "manifest_parcel_count": mc,
                    })

        parity_ok = (
            len(capacity_mismatches) == 0
            and len(parcel_mismatches) == 0
            and total_expected == total_actual
        )
        return {
            "parity_ok": parity_ok,
            "capacity_mismatches": capacity_mismatches,
            "parcel_mismatches": parcel_mismatches,
            "total_expected_parcels": total_expected,
            "total_actual_parcels": total_actual,
        }
