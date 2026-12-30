# RouteRecover — Logistics Incident Diagnosis & Atomic Recovery (`b4_logistics_rec_16956`)

Original Harbor-format benchmark task for **ClawHunt Order `#16956`** (`B4 故障诊断与恢复·物流调度·困难·#07943`): diagnoses and atomically recovers **3 coupled synthetic logistics incidents** across 5 Python/SQLite modules (`manifest_store.py`, `dispatch_worker.py`, `dlq_replay.py`, `recon_checker.py`, `incident_ctl.py`, plus `db.py` & `seed_data.py`):
1. **Orphaned capacity locks** (expired UTC leases leaking reserved vehicle capacity).
2. **Stuck in-transit manifests** (stale manifests beyond threshold blocking fulfillment parity).
3. **DLQ webhook replay backlog** (duplicate `idempotency_key` deliveries plus a poison corrupt payload).

## Acceptance Criteria Mapping (AC 1–6)

| AC | Requirement | Files & Verified Result |
| :--- | :--- | :--- |
| **AC 1** | Reproducible Harbor package (spec, env, ref, tests) | `task.toml`, `instruction.md`, `environment/`, `solution/`, `tests/test_outputs.py`, `ci/` |
| **AC 2** | Reference passes; empty/baseline fails | `audit/reference_test.log` (`40/40 OK`), `audit/baseline_test.log` |
| **AC 3** | Mutation testing validation | `audit/run_mutation_tests.py`, `audit/mutation_report.json` (`12/12 KILLED`) |
| **AC 4** | Milestones, DAG & checkpoints | `milestones/dependency_graph.md`, `milestones/checkpoints/check_m1..m5.py` (`5/5 PASS`), `milestones/run_metrics.json` |
| **AC 5** | Blind model trial & anti-cheat audit | `audit/model_trial_trace.md`, `audit/model_trial_grade.json` (`40/40 + 5/5`), `audit/verify_anticheat.py`, `audit/anticheat_report.json` (`overall_passed: true`, Python 3.11 AST OK) |
| **AC 6** | Provenance & AI-training license | `LICENSE_AND_PROVENANCE.md`, `SHA256SUMS.txt` |

## One-Command Verification

```bash
# 1. Verify file integrity
sha256sum -c SHA256SUMS.txt

# 2. Confirm baseline v1 passes legacy checks (01-08) and fails recovery checks
ROUTERECOVER_TEST_ROOT="$PWD/environment" python3 -B -m unittest discover -s tests -v

# 3. Apply reference solution to clean temp copy (40/40 PASS + M1-M5 PASS)
TMP="$(mktemp -d)" && cp -r environment/app "$TMP/app" && bash solution/solve.sh "$TMP/app"
ROUTERECOVER_TEST_ROOT="$TMP" python3 -B -m unittest discover -s tests -v
for i in 1 2 3 4 5; do ROUTERECOVER_TEST_ROOT="$TMP" python3 -B "milestones/checkpoints/check_m${i}.py"; done
rm -rf "$TMP"

# 4. Run 12-mutant validation, anti-cheat (+ Python 3.11 AST check), or Docker CI
python3 -B audit/run_mutation_tests.py
python3 -B audit/verify_anticheat.py
bash ci/verify_docker.sh
```

> Ready-to-enable GitHub Actions workflow template lives at `ci/github_actions_verify.yml` (kept under `ci/` because the publishing token carries `public_repo` without `workflow` scope). See `audit/ENVIRONMENT_NOTE.md` for honest host runtime disclosure.
