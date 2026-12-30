#!/usr/bin/env python3
"""Milestone M3 checkpoint: Idempotent DLQ replay, poison quarantine & checkpoint."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = os.environ.get("ROUTERECOVER_TEST_ROOT") or str(Path(__file__).resolve().parents[2] / "environment")
sys.path.insert(0, ROOT)

from app import Database, DlqReplayService, ManifestStore, seed_database  # noqa: E402


def main() -> int:
    errors: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(os.path.join(tmp, "m3.db"))
        seed_database(db)
        ms = ManifestStore(db)
        dlq = DlqReplayService(db, ms)
        r = dlq.replay_dlq("main", as_of="2026-12-30T12:00:00Z")
        if r["replayed"] != 3 or r["duplicates"] != 2 or r["poisoned"] != 1 or r["checkpoint_seq"] != 6:
            errors.append("dlq_counts_wrong")
        r2 = dlq.replay_dlq("main", as_of="2026-12-30T12:01:00Z")
        if r2["replayed"] != 0 or r2["checkpoint_seq"] != 6:
            errors.append("dlq_not_idempotent")
        db.close()
    passed = not errors
    print(json.dumps({"checkpoint": "m3", "passed": passed, "errors": errors}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
