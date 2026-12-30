#!/usr/bin/env python3
"""Milestone M5 checkpoint: Atomic full recovery & SHA-256 audit chain."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = os.environ.get("ROUTERECOVER_TEST_ROOT") or str(Path(__file__).resolve().parents[2] / "environment")
sys.path.insert(0, ROOT)

from app import Database, DispatchWorker, DlqReplayService, IncidentController, ManifestStore, ReconChecker, seed_database  # noqa: E402


def main() -> int:
    errors: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(os.path.join(tmp, "m5.db"))
        seed_database(db)
        ms = ManifestStore(db)
        w = DispatchWorker(db, ms)
        dlq = DlqReplayService(db, ms)
        rc = ReconChecker(db)
        ctl = IncidentController(db, ms, w, dlq, rc)
        try:
            ctl.run_full_recovery("2026-12-30T12:00:00Z", fail_after_step="dlq")
            errors.append("injected_failure_not_raised")
        except RuntimeError:
            pass
        if ctl.verify_audit_chain()["length"] != 0:
            errors.append("rollback_left_audit_rows")
        res = ctl.run_full_recovery("2026-12-30T12:00:00Z")
        if not res["audit_valid"] or not res["reconciliation"]["parity_ok"]:
            errors.append("full_recovery_failed")
        db.close()
    passed = not errors
    print(json.dumps({"checkpoint": "m5", "passed": passed, "errors": errors}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
