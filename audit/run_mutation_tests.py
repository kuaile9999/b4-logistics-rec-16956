#!/usr/bin/env python3
"""12-mutant validation harness for RouteRecover (b4_logistics_rec_16956)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

PKG_ROOT = Path(__file__).resolve().parent.parent
ENV_APP = PKG_ROOT / "environment" / "app"
REF_APP = PKG_ROOT / "solution" / "ref_app"
OUT_PATH = PKG_ROOT / "audit" / "mutation_report.json"

MUTANTS = [
    ("M01", "dispatch_worker.py", "Skip stuck manifest recovery transition",
     'self.manifests.transition_manifest_status(r["id"], "stuck", updated_at=as_of_utc)', "pass"),
    ("M02", "dlq_replay.py", "Bypass DLQ idempotency deduplication check",
     "if dup_row is not None:", "if False:"),
    ("M03", "dispatch_worker.py", "Skip releasing vehicle reserved_kg on expired lock reclaim",
     'conn.execute(\n                    "UPDATE vehicles SET reserved_kg = MAX(0, reserved_kg - ?) WHERE id = ?",\n                    (int(r["weight_kg"]), r["vehicle_id"]),\n                )',
     "pass"),
    ("M04", "incident_ctl.py", "Break atomic recovery transaction (commit each step separately)",
     'with self.db.transaction():\n            reclaimed = self.worker.reclaim_expired_locks(ts)\n            self.append_audit_event("locks.reclaimed", actor, reclaimed, created_at_utc=ts)\n            if fail_after_step == "locks":\n                raise RuntimeError("injected_failure_locks")\n\n            recovered = self.worker.recover_stuck_manifests(ts, stale_after_minutes=stale_after_minutes)\n            self.append_audit_event("manifests.recovered", actor, recovered, created_at_utc=ts)\n            if fail_after_step == "manifests":\n                raise RuntimeError("injected_failure_manifests")\n\n            dlq_res = self.dlq.replay_dlq(stream_name=stream_name, as_of=ts)\n            self.append_audit_event("dlq.replayed", actor, dlq_res, created_at_utc=ts)\n            if fail_after_step == "dlq":\n                raise RuntimeError("injected_failure_dlq")\n\n            recon_res = self.recon.reconcile_fleet_and_parcels()\n            self.append_audit_event("recon.checked", actor, recon_res, created_at_utc=ts)\n            audit_valid = self.verify_audit_chain()["valid"]',
     'reclaimed = self.worker.reclaim_expired_locks(ts)\n        self.append_audit_event("locks.reclaimed", actor, reclaimed, created_at_utc=ts)\n        if fail_after_step == "locks":\n            raise RuntimeError("injected_failure_locks")\n        recovered = self.worker.recover_stuck_manifests(ts, stale_after_minutes=stale_after_minutes)\n        self.append_audit_event("manifests.recovered", actor, recovered, created_at_utc=ts)\n        if fail_after_step == "manifests":\n            raise RuntimeError("injected_failure_manifests")\n        dlq_res = self.dlq.replay_dlq(stream_name=stream_name, as_of=ts)\n        self.append_audit_event("dlq.replayed", actor, dlq_res, created_at_utc=ts)\n        if fail_after_step == "dlq":\n            raise RuntimeError("injected_failure_dlq")\n        recon_res = self.recon.reconcile_fleet_and_parcels()\n        self.append_audit_event("recon.checked", actor, recon_res, created_at_utc=ts)\n        audit_valid = self.verify_audit_chain()["valid"]'),
    ("M05", "recon_checker.py", "Ignore parcel ledger mismatch in reconciler",
     "if not (exp == act == mc):", "if False:"),
    ("M06", "dlq_replay.py", "Skip advancing replay checkpoint last_seq",
     "new_seq = max(orig_seq, last_seq)", "new_seq = orig_seq"),
    ("M07", "db.py", "Ignore timezone offset during UTC normalization",
     'return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")',
     'return dt.strftime("%Y-%m-%dT%H:%M:%SZ")'),
    ("M08", "incident_ctl.py", "Ignore prev_hash mismatch in audit chain",
     'if r["prev_hash"] != expected_prev:', "if False:"),
    ("M09", "manifest_store.py", "Bypass manifest FSM transition guard",
     "if new_status not in ALLOWED_MANIFEST_TRANSITIONS.get(cur, set()):", "if False:"),
    ("M10", "manifest_store.py", "Allow non-positive weight_kg on manifest creation",
     "if not is_strict_int(weight_kg) or weight_kg <= 0:", "if False:"),
    ("M11", "dlq_replay.py", "Silently swallow corrupt DLQ event even when raise_on_corrupt=True",
     "if raise_on_corrupt:", "if False:"),
    ("M12", "manifest_store.py", "Break legacy v1 response key weight_kg",
     '"SELECT id, origin_hub, dest_hub, vehicle_id, weight_kg, parcel_count, status, updated_at_utc "',
     '"SELECT id, origin_hub, dest_hub, vehicle_id, weight_kg AS mass_kg, parcel_count, status, updated_at_utc "'),
]


def _extract_killing_tests(output: str) -> list[str]:
    hits = []
    for line in output.splitlines():
        m = re.match(r"^(?:FAIL|ERROR):\s+(test_\w+)", line.strip())
        if m:
            hits.append(m.group(1))
    return sorted(set(hits))


def main() -> int:
    started = datetime.now(timezone.utc)
    results = []
    for mid, rel_file, desc, old, new in MUTANTS:
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "app"
            shutil.copytree(ENV_APP, app_dir)
            for f in REF_APP.glob("*.py"):
                shutil.copy2(f, app_dir / f.name)
            target = app_dir / rel_file
            src = target.read_text(encoding="utf-8")
            assert old in src, f"{mid}: pattern not found in {rel_file}"
            target.write_text(src.replace(old, new, 1), encoding="utf-8")

            env = os.environ.copy()
            env["ROUTERECOVER_TEST_ROOT"] = tmp
            t0 = datetime.now(timezone.utc)
            proc = subprocess.run(
                [sys.executable, "-B", "-m", "unittest", "discover", "-s", str(PKG_ROOT / "tests")],
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            dur_ms = int((datetime.now(timezone.utc) - t0).total_seconds() * 1000)
            combined = proc.stdout + "\n" + proc.stderr
            killed = proc.returncode != 0
            results.append({
                "mutant_id": mid,
                "file": rel_file,
                "description": desc,
                "status": "KILLED" if killed else "SURVIVED",
                "exit_code": proc.returncode,
                "duration_ms": dur_ms,
                "killing_tests": _extract_killing_tests(combined),
            })

    finished = datetime.now(timezone.utc)
    killed_cnt = sum(1 for r in results if r["status"] == "KILLED")
    report = {
        "started_at": started.isoformat(),
        "finished_at": finished.isoformat(),
        "total_mutants": len(results),
        "killed": killed_cnt,
        "survived": len(results) - killed_cnt,
        "kill_rate_pct": round(100.0 * killed_cnt / len(results), 1),
        "mutants": results,
    }
    OUT_PATH.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"MUTATION_SUMMARY: {killed_cnt}/{len(results)} killed ({report['kill_rate_pct']}%)")
    for r in results:
        print(f"  {r['mutant_id']} ({r['file']}): {r['status']} tests={r['killing_tests']}")
    return 0 if killed_cnt == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
