#!/usr/bin/env python3
"""Milestone M2 checkpoint: UTC lock reclamation & stuck manifest recovery."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = os.environ.get("ROUTERECOVER_TEST_ROOT") or str(Path(__file__).resolve().parents[2] / "environment")
sys.path.insert(0, ROOT)

from app import Database, DispatchWorker, ManifestStore, seed_database  # noqa: E402


def main() -> int:
    errors: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(os.path.join(tmp, "m2.db"))
        seed_database(db)
        ms = ManifestStore(db)
        w = DispatchWorker(db, ms)
        rec_l = w.reclaim_expired_locks("2026-12-30T12:00:00Z")
        if rec_l["count"] != 2 or rec_l["released_weight_kg"] != 95:
            errors.append("orphan_lock_reclaim_wrong")
        rec_m = w.recover_stuck_manifests("2026-12-30T12:00:00Z")
        if rec_m["count"] != 3:
            errors.append("stuck_recovery_wrong")
        db.close()
    passed = not errors
    print(json.dumps({"checkpoint": "m2", "passed": passed, "errors": errors}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
