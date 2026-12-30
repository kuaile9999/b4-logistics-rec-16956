#!/usr/bin/env python3
"""Milestone M4 checkpoint: Capacity & parcel conservation reconciler."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = os.environ.get("ROUTERECOVER_TEST_ROOT") or str(Path(__file__).resolve().parents[2] / "environment")
sys.path.insert(0, ROOT)

from app import Database, ReconChecker, seed_database  # noqa: E402


def main() -> int:
    errors: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(os.path.join(tmp, "m4.db"))
        seed_database(db)
        rc = ReconChecker(db)
        if not rc.reconcile_fleet_and_parcels()["parity_ok"]:
            errors.append("baseline_parity_should_match")
        with db.transaction() as conn:
            conn.execute("UPDATE parcel_ledger SET actual_parcels = actual_parcels + 1 WHERE manifest_id = 'MAN-OK-05'")
        if rc.reconcile_fleet_and_parcels()["parity_ok"]:
            errors.append("parcel_mismatch_missed")
        db.close()
    passed = not errors
    print(json.dumps({"checkpoint": "m4", "passed": passed, "errors": errors}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
