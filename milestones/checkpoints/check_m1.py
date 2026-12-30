#!/usr/bin/env python3
"""Milestone M1 checkpoint: Manifest validation & strict FSM."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = os.environ.get("ROUTERECOVER_TEST_ROOT") or str(Path(__file__).resolve().parents[2] / "environment")
sys.path.insert(0, ROOT)

from app import Database, ManifestStore, seed_database  # noqa: E402


def main() -> int:
    errors: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(os.path.join(tmp, "m1.db"))
        seed_database(db)
        ms = ManifestStore(db)
        try:
            ms.create_manifest_v1("HUB-N1", "HUB-S1", "VEH-04", -5, 2)
            errors.append("negative_weight_accepted")
        except ValueError:
            pass
        try:
            ms.transition_manifest_status("MAN-OK-04", "completed")
            errors.append("invalid_fsm_allowed")
        except ValueError:
            pass
        if ms.transition_manifest_status("MAN-OK-04", "in_transit")["status"] != "in_transit":
            errors.append("valid_fsm_failed")
        db.close()
    passed = not errors
    print(json.dumps({"checkpoint": "m1", "passed": passed, "errors": errors}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
