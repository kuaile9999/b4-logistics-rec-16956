"""Independent verification suite for RouteRecover (40 unittest/pytest-compatible tests)."""
from __future__ import annotations

import hashlib
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

TEST_ROOT = os.environ.get("ROUTERECOVER_TEST_ROOT")
if not TEST_ROOT:
    TEST_ROOT = str(Path(__file__).resolve().parent.parent / "environment")
if TEST_ROOT not in sys.path:
    sys.path.insert(0, TEST_ROOT)

from app import (  # noqa: E402
    ALLOWED_MANIFEST_TRANSITIONS,
    Database,
    DispatchWorker,
    DlqReplayService,
    IncidentController,
    ManifestStore,
    ReconChecker,
    seed_database,
)


class RouteRecoverTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(os.path.join(self._tmp.name, "routerecover.db"))
        seed_database(self.db)
        self.manifests = ManifestStore(self.db)
        self.worker = DispatchWorker(self.db, self.manifests)
        self.dlq = DlqReplayService(self.db, self.manifests)
        self.recon = ReconChecker(self.db)
        self.ctl = IncidentController(self.db, self.manifests, self.worker, self.dlq, self.recon)

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    # ---- 01-08: Baseline v1 regression (PASS on baseline v1) ----
    def test_01_seed_manifests_count(self) -> None:
        items = self.manifests.list_manifests()
        self.assertEqual(len(items), 12)

    def test_02_seed_stuck_candidates_in_transit(self) -> None:
        for mid in ("MAN-STUCK-1", "MAN-STUCK-2", "MAN-STUCK-3"):
            self.assertEqual(self.manifests.get_manifest(mid)["status"], "in_transit")

    def test_03_get_manifest_legacy_keys(self) -> None:
        m = self.manifests.get_manifest("MAN-OK-01")
        for key in ("id", "origin_hub", "dest_hub", "vehicle_id", "weight_kg", "parcel_count", "status", "updated_at_utc"):
            self.assertIn(key, m)
        self.assertEqual(m["weight_kg"], 30)
        self.assertEqual(m["parcel_count"], 12)

    def test_04_list_manifests_filter_status(self) -> None:
        cancelled = self.manifests.list_manifests("cancelled")
        self.assertEqual([m["id"] for m in cancelled], ["MAN-CXL-08"])

    def test_05_get_unknown_manifest_raises(self) -> None:
        with self.assertRaises(ValueError):
            self.manifests.get_manifest("MAN-NOPE")

    def test_06_create_manifest_v1_roundtrip(self) -> None:
        m = self.manifests.create_manifest_v1("HUB-N1", "HUB-S1", "VEH-04", 25, 7, manifest_id="MAN-V1-NEW")
        self.assertEqual(m["id"], "MAN-V1-NEW")
        self.assertEqual(m["status"], "pending")
        self.assertEqual(m["weight_kg"], 25)

    def test_07_fsm_table_present(self) -> None:
        self.assertIn("in_transit", ALLOWED_MANIFEST_TRANSITIONS["pending"])
        self.assertEqual(ALLOWED_MANIFEST_TRANSITIONS["completed"], set())

    def test_08_dlq_seed_events_present(self) -> None:
        with self.db.lock:
            cnt = self.db.conn.execute("SELECT COUNT(*) AS c FROM dlq_events").fetchone()["c"]
        self.assertEqual(cnt, 6)

    # ---- 09-16: ManifestStore validation & strict FSM ----
    def test_09_create_manifest_rejects_non_positive_weight(self) -> None:
        with self.assertRaises(ValueError):
            self.manifests.create_manifest_v1("HUB-N1", "HUB-S1", "VEH-04", -10, 5)
        with self.assertRaises(ValueError):
            self.manifests.create_manifest_v1("HUB-N1", "HUB-S1", "VEH-04", 0, 5)
        with self.assertRaises(ValueError):
            self.manifests.create_manifest_v1("HUB-N1", "HUB-S1", "VEH-04", True, 5)

    def test_10_create_manifest_rejects_non_positive_parcels(self) -> None:
        with self.assertRaises(ValueError):
            self.manifests.create_manifest_v1("HUB-N1", "HUB-S1", "VEH-04", 10, 0)
        with self.assertRaises(ValueError):
            self.manifests.create_manifest_v1("HUB-N1", "HUB-S1", "VEH-04", 10, -3)

    def test_11_create_manifest_rejects_unknown_hub_or_vehicle(self) -> None:
        with self.assertRaises(ValueError):
            self.manifests.create_manifest_v1("HUB-BAD", "HUB-S1", "VEH-04", 10, 3)
        with self.assertRaises(ValueError):
            self.manifests.create_manifest_v1("HUB-N1", "HUB-S1", "VEH-GHOST", 10, 3)

    def test_12_create_manifest_normalizes_utc_timestamp(self) -> None:
        m = self.manifests.create_manifest_v1(
            "HUB-N1", "HUB-S1", "VEH-04", 10, 3, updated_at="2026-12-30T08:00:00+08:00"
        )
        self.assertEqual(m["updated_at_utc"], "2026-12-30T00:00:00Z")

    def test_13_create_manifest_rejects_naive_timestamp(self) -> None:
        with self.assertRaises(ValueError):
            self.manifests.create_manifest_v1(
                "HUB-N1", "HUB-S1", "VEH-04", 10, 3, updated_at="2026-12-30T08:00:00"
            )

    def test_14_manifest_fsm_valid_chain(self) -> None:
        m = self.manifests.create_manifest_v1("HUB-N1", "HUB-E1", "VEH-06", 12, 4)
        self.assertEqual(self.manifests.transition_manifest_status(m["id"], "in_transit")["status"], "in_transit")
        self.assertEqual(self.manifests.transition_manifest_status(m["id"], "stuck")["status"], "stuck")
        self.assertEqual(self.manifests.transition_manifest_status(m["id"], "in_transit")["status"], "in_transit")
        self.assertEqual(self.manifests.transition_manifest_status(m["id"], "completed")["status"], "completed")

    def test_15_manifest_fsm_rejects_invalid_transitions(self) -> None:
        # pending -> completed invalid
        with self.assertRaises(ValueError):
            self.manifests.transition_manifest_status("MAN-OK-04", "completed")
        # completed -> cancelled invalid
        with self.assertRaises(ValueError):
            self.manifests.transition_manifest_status("MAN-OK-01", "cancelled")

    def test_16_manifest_cancel_marks_ledger_cancelled(self) -> None:
        self.manifests.transition_manifest_status("MAN-OK-04", "cancelled")
        with self.db.lock:
            row = self.db.conn.execute("SELECT status FROM parcel_ledger WHERE manifest_id = 'MAN-OK-04'").fetchone()
        self.assertEqual(row["status"], "cancelled")

    # ---- 17-24: DispatchWorker UTC lease reclamation & stuck manifest recovery ----
    def test_17_acquire_lock_and_reject_oversell(self) -> None:
        lk = self.worker.acquire_lock("VEH-06", "MAN-OK-06", 50, "2026-12-30T20:00:00Z")
        self.assertEqual(lk["status"], "active")
        with self.assertRaises(ValueError):
            self.worker.acquire_lock("VEH-06", "MAN-OK-06", 80, "2026-12-30T20:00:00Z")

    def test_18_acquire_lock_utc_normalization(self) -> None:
        lk = self.worker.acquire_lock("VEH-06", "MAN-OK-06", 10, "2026-12-30T19:00:00-05:00")
        self.assertEqual(lk["lease_expires_at_utc"], "2026-12-31T00:00:00Z")

    def test_19_reclaim_expired_locks_frees_orphan_capacity(self) -> None:
        res = self.worker.reclaim_expired_locks("2026-12-30T12:00:00Z")
        self.assertEqual(res["reclaimed_ids"], ["LOCK-ORPHAN-1", "LOCK-ORPHAN-2"])
        self.assertEqual(res["released_weight_kg"], 95)
        self.assertEqual(res["count"], 2)
        with self.db.lock:
            v1 = self.db.conn.execute("SELECT reserved_kg FROM vehicles WHERE id = 'VEH-01'").fetchone()["reserved_kg"]
            v2 = self.db.conn.execute("SELECT reserved_kg FROM vehicles WHERE id = 'VEH-02'").fetchone()["reserved_kg"]
        self.assertEqual(v1, 40)
        self.assertEqual(v2, 35)

    def test_20_reclaim_expired_locks_utc_cutoff_exact(self) -> None:
        # 2026-12-30T16:59:59+08:00 == 2026-12-30T08:59:59Z (just before LOCK-ORPHAN-1 at 09:00Z)
        r0 = self.worker.reclaim_expired_locks("2026-12-30T16:59:59+08:00")
        self.assertEqual(r0["count"], 0)
        # 2026-12-30T17:00:00+08:00 == 2026-12-30T09:00:00Z (hits LOCK-ORPHAN-1 only)
        r1 = self.worker.reclaim_expired_locks("2026-12-30T17:00:00+08:00")
        self.assertEqual(r1["reclaimed_ids"], ["LOCK-ORPHAN-1"])

    def test_21_reclaim_expired_locks_idempotent(self) -> None:
        r1 = self.worker.reclaim_expired_locks("2026-12-30T12:00:00Z")
        r2 = self.worker.reclaim_expired_locks("2026-12-30T12:00:00Z")
        self.assertEqual(r1["count"], 2)
        self.assertEqual(r2["count"], 0)

    def test_22_recover_stuck_manifests_marks_3_stuck(self) -> None:
        res = self.worker.recover_stuck_manifests("2026-12-30T12:00:00Z", stale_after_minutes=120)
        self.assertEqual(res["recovered_ids"], ["MAN-STUCK-1", "MAN-STUCK-2", "MAN-STUCK-3"])
        self.assertEqual(res["count"], 3)
        self.assertEqual(self.manifests.get_manifest("MAN-OK-05")["status"], "in_transit")

    def test_23_recover_stuck_rejects_naive_and_negative_threshold(self) -> None:
        with self.assertRaises(ValueError):
            self.worker.recover_stuck_manifests("2026-12-30T12:00:00")
        with self.assertRaises(ValueError):
            self.worker.recover_stuck_manifests("2026-12-30T12:00:00Z", stale_after_minutes=-5)

    def test_24_acquire_lock_rejects_naive_and_negative_weight(self) -> None:
        with self.assertRaises(ValueError):
            self.worker.acquire_lock("VEH-06", "MAN-OK-06", -5, "2026-12-30T20:00:00Z")
        with self.assertRaises(ValueError):
            self.worker.acquire_lock("VEH-06", "MAN-OK-06", 5, "2026-12-30T20:00:00")

    # ---- 25-32: DLQ replay idempotency, poison quarantine, checkpoints ----
    def test_25_dlq_replay_dedup_and_poison_quarantine(self) -> None:
        res = self.dlq.replay_dlq("main", as_of="2026-12-30T12:00:00Z")
        # seq 1: dup (evt-dup-100), seq 2: replayed (evt-add-201), seq 3: dup (evt-add-201),
        # seq 4: poison (invalid json), seq 5: replayed (complete MAN-OK-09), seq 6: replayed (add 4 to MAN-OK-07)
        self.assertEqual(res["replayed"], 3)
        self.assertEqual(res["duplicates"], 2)
        self.assertEqual(res["poisoned"], 1)
        self.assertEqual(res["checkpoint_seq"], 6)
        self.assertEqual(self.manifests.get_manifest("MAN-OK-05")["parcel_count"], 9 + 3)
        self.assertEqual(self.manifests.get_manifest("MAN-OK-09")["status"], "completed")
        self.assertEqual(self.manifests.get_manifest("MAN-OK-07")["parcel_count"], 15 + 4)

    def test_26_dlq_replay_rerun_zero_duplicates(self) -> None:
        self.dlq.replay_dlq("main", as_of="2026-12-30T12:00:00Z")
        before = self.manifests.get_manifest("MAN-OK-05")["parcel_count"]
        r2 = self.dlq.replay_dlq("main", as_of="2026-12-30T12:05:00Z")
        self.assertEqual(r2["replayed"], 0)
        self.assertEqual(r2["checkpoint_seq"], 6)
        self.assertEqual(self.manifests.get_manifest("MAN-OK-05")["parcel_count"], before)

    def test_27_dlq_replay_raise_on_corrupt_rolls_back(self) -> None:
        with self.assertRaises(ValueError):
            self.dlq.replay_dlq("main", as_of="2026-12-30T12:00:00Z", raise_on_corrupt=True)
        # Checkpoint must remain 0 and MAN-OK-05 untouched due to rollback
        self.assertEqual(self.dlq.get_checkpoint("main"), 0)
        self.assertEqual(self.manifests.get_manifest("MAN-OK-05")["parcel_count"], 9)

    def test_28_dlq_replay_12_threads_idempotent(self) -> None:
        barrier = threading.Barrier(12)
        total_replayed = 0
        errors: list[Exception] = []
        rlock = threading.Lock()

        def worker() -> None:
            nonlocal total_replayed
            try:
                barrier.wait()
                r = self.dlq.replay_dlq("main", as_of="2026-12-30T12:00:00Z")
                with rlock:
                    total_replayed += r["replayed"]
            except Exception as exc:
                with rlock:
                    errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(errors, [])
        self.assertEqual(total_replayed, 3)
        self.assertEqual(self.manifests.get_manifest("MAN-OK-05")["parcel_count"], 12)

    def test_29_dlq_checkpoint_advances_monotonically(self) -> None:
        self.assertEqual(self.dlq.get_checkpoint("main"), 0)
        self.dlq.replay_dlq("main", as_of="2026-12-30T12:00:00Z")
        self.assertEqual(self.dlq.get_checkpoint("main"), 6)
        self.dlq.replay_dlq("main", as_of="2026-12-30T12:01:00Z")
        self.assertEqual(self.dlq.get_checkpoint("main"), 6)

    def test_30_dlq_poison_row_marked_status_poison(self) -> None:
        self.dlq.replay_dlq("main", as_of="2026-12-30T12:00:00Z")
        with self.db.lock:
            st = self.db.conn.execute("SELECT status FROM dlq_events WHERE seq = 4").fetchone()["status"]
        self.assertEqual(st, "poison")

    def test_31_dlq_duplicate_key_even_with_higher_seq(self) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO dlq_events VALUES (7, 'main', 'evt-add-501', '{\"manifest_id\":\"MAN-OK-07\",\"action\":\"add_parcels\",\"delta_parcels\":9}', 'pending', '2026-12-30T10:30:00Z')"
            )
        r = self.dlq.replay_dlq("main", as_of="2026-12-30T12:00:00Z")
        self.assertEqual(r["duplicates"], 3)
        self.assertEqual(self.manifests.get_manifest("MAN-OK-07")["parcel_count"], 19)

    def test_32_dlq_empty_stream_returns_zeros(self) -> None:
        r = self.dlq.replay_dlq("other_stream", as_of="2026-12-30T12:00:00Z")
        self.assertEqual(r, {"stream_name": "other_stream", "replayed": 0, "duplicates": 0, "poisoned": 0, "checkpoint_seq": 0})

    # ---- 33-40: Recon parity, atomic full recovery, audit chain, E2E ----
    def test_33_recon_detects_capacity_drift(self) -> None:
        with self.db.transaction() as conn:
            conn.execute("UPDATE vehicles SET reserved_kg = reserved_kg + 15 WHERE id = 'VEH-04'")
        rec = self.recon.reconcile_fleet_and_parcels()
        self.assertFalse(rec["parity_ok"])
        self.assertEqual(len(rec["capacity_mismatches"]), 1)
        self.assertEqual(rec["capacity_mismatches"][0]["vehicle_id"], "VEH-04")

    def test_34_recon_detects_parcel_count_mismatch(self) -> None:
        with self.db.transaction() as conn:
            conn.execute("UPDATE parcel_ledger SET actual_parcels = actual_parcels + 2 WHERE manifest_id = 'MAN-OK-05'")
        rec = self.recon.reconcile_fleet_and_parcels()
        self.assertFalse(rec["parity_ok"])
        self.assertEqual(len(rec["parcel_mismatches"]), 1)
        self.assertEqual(rec["parcel_mismatches"][0]["manifest_id"], "MAN-OK-05")

    def test_35_full_recovery_atomic_rollback_on_locks_failure(self) -> None:
        with self.assertRaises(RuntimeError):
            self.ctl.run_full_recovery("2026-12-30T12:00:00Z", fail_after_step="locks")
        self.assertEqual(self.dlq.get_checkpoint("main"), 0)
        self.assertEqual(self.ctl.verify_audit_chain()["length"], 0)
        with self.db.lock:
            v1 = self.db.conn.execute("SELECT reserved_kg FROM vehicles WHERE id = 'VEH-01'").fetchone()["reserved_kg"]
        self.assertEqual(v1, 95)

    def test_36_full_recovery_atomic_rollback_on_dlq_failure(self) -> None:
        with self.assertRaises(RuntimeError):
            self.ctl.run_full_recovery("2026-12-30T12:00:00Z", fail_after_step="dlq")
        # Even locks & stuck manifests from steps 1 & 2 must be rolled back
        self.assertEqual(self.manifests.get_manifest("MAN-STUCK-1")["status"], "in_transit")
        self.assertEqual(self.dlq.get_checkpoint("main"), 0)
        self.assertEqual(self.ctl.verify_audit_chain()["length"], 0)

    def test_37_audit_chain_detects_forged_prev_hash(self) -> None:
        self.ctl.append_audit_event("ev.one", "sre", {"k": 1}, "2026-12-30T12:00:00Z")
        e2 = self.ctl.append_audit_event("ev.two", "sre", {"k": 2}, "2026-12-30T12:01:00Z")
        bad_prev = "f" * 64
        forged_hash = hashlib.sha256(
            f"2|{bad_prev}|ev.two|sre|{{\"k\":2}}|{e2['created_at_utc']}".encode("utf-8")
        ).hexdigest()
        with self.db.transaction() as conn:
            conn.execute("UPDATE audit_events SET prev_hash = ?, entry_hash = ? WHERE seq = 2", (bad_prev, forged_hash))
        check = self.ctl.verify_audit_chain()
        self.assertFalse(check["valid"])
        self.assertEqual(check["broken_seq"], 2)

    def test_38_audit_chain_detects_payload_tamper(self) -> None:
        self.ctl.append_audit_event("ev.one", "sre", {"released": 95}, "2026-12-30T12:00:00Z")
        with self.db.transaction() as conn:
            conn.execute("UPDATE audit_events SET payload_json = '{\"released\":0}' WHERE seq = 1")
        check = self.ctl.verify_audit_chain()
        self.assertFalse(check["valid"])
        self.assertEqual(check["broken_seq"], 1)

    def test_39_recon_ignores_cancelled_manifest_in_parcel_totals(self) -> None:
        with self.db.transaction() as conn:
            conn.execute("UPDATE parcel_ledger SET actual_parcels = 999 WHERE manifest_id = 'MAN-CXL-08'")
        rec = self.recon.reconcile_fleet_and_parcels()
        self.assertTrue(rec["parity_ok"])

    def test_40_end_to_end_full_recovery_all_3_incidents(self) -> None:
        res = self.ctl.run_full_recovery("2026-12-30T12:00:00Z", actor="sre_oncall")
        self.assertEqual(res["reclaimed"]["count"], 2)
        self.assertEqual(res["reclaimed"]["released_weight_kg"], 95)
        self.assertEqual(res["recovered"]["count"], 3)
        self.assertEqual(res["dlq"]["replayed"], 3)
        self.assertEqual(res["dlq"]["duplicates"], 2)
        self.assertEqual(res["dlq"]["poisoned"], 1)
        self.assertTrue(res["reconciliation"]["parity_ok"])
        self.assertTrue(res["audit_valid"])
        self.assertEqual(self.ctl.verify_audit_chain()["length"], 4)
        # Re-running recovery must be a safe no-op
        res2 = self.ctl.run_full_recovery("2026-12-30T12:05:00Z", actor="sre_oncall")
        self.assertEqual(res2["reclaimed"]["count"], 0)
        self.assertEqual(res2["recovered"]["count"], 0)
        self.assertEqual(res2["dlq"]["replayed"], 0)
        self.assertTrue(res2["reconciliation"]["parity_ok"])
        self.assertTrue(res2["audit_valid"])


if __name__ == "__main__":
    unittest.main()
