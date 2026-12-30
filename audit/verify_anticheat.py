#!/usr/bin/env python3
"""Anti-cheat, isolation, secret/PII scan, Python 3.11 AST check, and 5-seed dynamic fuzzing."""
from __future__ import annotations

import ast
import hashlib
import json
import os
import random
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

PKG_ROOT = Path(__file__).resolve().parent.parent
ENV_APP = PKG_ROOT / "environment" / "app"
REF_APP = PKG_ROOT / "solution" / "ref_app"
TESTS_FILE = PKG_ROOT / "tests" / "test_outputs.py"
DOCKERFILE = PKG_ROOT / "environment" / "Dockerfile"
OUT_PATH = PKG_ROOT / "audit" / "anticheat_report.json"


def check_isolation() -> dict:
    df = DOCKERFILE.read_text(encoding="utf-8")
    copies_sol = bool(re.search(r"^\s*COPY\s+.*solution", df, flags=re.M | re.I))
    has_solve = (ENV_APP / "solve.sh").exists() or (ENV_APP.parent / "solution").exists()
    base_dlq = (ENV_APP / "dlq_replay.py").read_text(encoding="utf-8")
    return {
        "passed": (not copies_sol) and (not has_solve) and ("NotImplementedError" in base_dlq),
        "dockerfile_copies_solution": copies_sol,
        "solve_artifacts_in_environment": has_solve,
        "baseline_is_unsolved": "NotImplementedError" in base_dlq,
    }


def check_py311_ast() -> dict:
    checked = 0
    errors = []
    for p in sorted(PKG_ROOT.rglob("*.py")):
        try:
            ast.parse(p.read_text(encoding="utf-8"), filename=str(p.relative_to(PKG_ROOT)), feature_version=(3, 11))
            checked += 1
        except SyntaxError as exc:
            errors.append({"file": str(p.relative_to(PKG_ROOT)), "error": str(exc)})
    return {"passed": len(errors) == 0, "files_checked": checked, "errors": errors}


def check_secrets_and_pii() -> dict:
    pats = [
        ("github_classic_pat", re.compile(r"ghp_[A-Za-z0-9]{20,}")),
        ("github_fine_pat", re.compile(r"github_pat_[A-Za-z0-9_]{20,}")),
        ("clawhunt_key", re.compile(r"cph_[A-Za-z0-9]{16,}")),
        ("cn_mobile_phone", re.compile(r"\b1[3-9]\d{9}\b")),
        ("android_host_path", re.compile(r"/data/user/0/")),
        ("private_key_block", re.compile(r"BEGIN (?:RSA |EC )?PRIVATE KEY")),
    ]
    hits = []
    for p in sorted(PKG_ROOT.rglob("*")):
        if not p.is_file() or p.suffix in (".gz", ".zip", ".pyc") or p.name == "verify_anticheat.py":
            continue
        txt = p.read_text(encoding="utf-8", errors="ignore")
        for label, rx in pats:
            if rx.search(txt):
                hits.append({"file": str(p.relative_to(PKG_ROOT)), "pattern": label})
    return {"passed": len(hits) == 0, "hits": hits}


def check_dynamic_seeds() -> dict:
    seeds = [101, 2026, 77777, 314159, 987654]
    runs = []
    with tempfile.TemporaryDirectory() as tmp:
        app_dir = Path(tmp) / "app"
        shutil.copytree(ENV_APP, app_dir)
        for f in REF_APP.glob("*.py"):
            shutil.copy2(f, app_dir / f.name)
        sys.path.insert(0, str(tmp))
        from app import Database, DispatchWorker, DlqReplayService, IncidentController, ManifestStore, ReconChecker, seed_database

        for seed in seeds:
            rng = random.Random(seed)
            db = Database(os.path.join(tmp, f"fz_{seed}.db"))
            seed_database(db)
            ms = ManifestStore(db)
            w = DispatchWorker(db, ms)
            dlq = DlqReplayService(db, ms)
            rc = ReconChecker(db)
            ctl = IncidentController(db, ms, w, dlq, rc)

            extra_delta = rng.randint(1, 9)
            with db.transaction() as conn:
                conn.execute(
                    "INSERT INTO dlq_events VALUES (7, 'main', ?, ?, 'pending', '2026-12-30T11:00:00Z')",
                    (f"fz-evt-{seed}", json.dumps({"manifest_id": "MAN-OK-05", "action": "add_parcels", "delta_parcels": extra_delta})),
                )
            res = ctl.run_full_recovery("2026-12-30T12:00:00Z", actor=f"fuzz-{seed}")
            ok = res["reconciliation"]["parity_ok"] and res["audit_valid"] and res["dlq"]["replayed"] == 4
            runs.append({"seed": seed, "passed": ok, "replayed": res["dlq"]["replayed"], "audit_ok": res["audit_valid"]})
            db.close()
    return {"passed": all(r["passed"] for r in runs), "runs": runs}


def main() -> int:
    iso = check_isolation()
    ast311 = check_py311_ast()
    sec = check_secrets_and_pii()
    fuzz = check_dynamic_seeds()
    report = {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "tests_sha256": hashlib.sha256(TESTS_FILE.read_bytes()).hexdigest(),
        "checks": {
            "solution_isolation": iso,
            "python_311_ast_syntax": ast311,
            "zero_secrets_or_pii": sec,
            "dynamic_multi_seed_fuzz": fuzz,
        },
        "overall_passed": iso["passed"] and ast311["passed"] and sec["passed"] and fuzz["passed"],
    }
    OUT_PATH.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if report["overall_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
