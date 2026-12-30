"""Atomic incident recovery controller & SHA-256 hash-chained audit trail (reference)."""
from __future__ import annotations

import hashlib
import json

from .db import Database, normalize_utc
from .dispatch_worker import DispatchWorker
from .dlq_replay import DlqReplayService
from .manifest_store import ManifestStore
from .recon_checker import ReconChecker

GENESIS_HASH = "0" * 64


def _compute_entry_hash(seq: int, prev_hash: str, event_type: str, actor: str, payload_json: str, created_at_utc: str) -> str:
    raw = f"{seq}|{prev_hash}|{event_type}|{actor}|{payload_json}|{created_at_utc}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class IncidentController:
    def __init__(
        self,
        db: Database,
        manifests: ManifestStore,
        worker: DispatchWorker,
        dlq: DlqReplayService,
        recon: ReconChecker,
    ) -> None:
        self.db = db
        self.manifests = manifests
        self.worker = worker
        self.dlq = dlq
        self.recon = recon

    def append_audit_event(
        self,
        event_type: str,
        actor: str,
        payload: dict,
        created_at_utc: str | None = None,
    ) -> dict:
        ts = normalize_utc(created_at_utc)
        payload_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        with self.db.transaction() as conn:
            last = conn.execute(
                "SELECT seq, entry_hash FROM audit_events ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            if last is None:
                seq = 1
                prev_hash = GENESIS_HASH
            else:
                seq = int(last["seq"]) + 1
                prev_hash = last["entry_hash"]
            entry_hash = _compute_entry_hash(seq, prev_hash, event_type, actor, payload_json, ts)
            conn.execute(
                "INSERT INTO audit_events (seq, prev_hash, entry_hash, event_type, actor, payload_json, created_at_utc) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (seq, prev_hash, entry_hash, event_type, actor, payload_json, ts),
            )
        return {
            "seq": seq,
            "prev_hash": prev_hash,
            "entry_hash": entry_hash,
            "event_type": event_type,
            "actor": actor,
            "payload": payload,
            "created_at_utc": ts,
        }

    def verify_audit_chain(self) -> dict:
        with self.db.lock:
            rows = self.db.conn.execute(
                "SELECT seq, prev_hash, entry_hash, event_type, actor, payload_json, created_at_utc "
                "FROM audit_events ORDER BY seq ASC"
            ).fetchall()
        expected_prev = GENESIS_HASH
        expected_seq = 1
        for r in rows:
            seq = int(r["seq"])
            if seq != expected_seq:
                return {"valid": False, "length": len(rows), "error": "sequence_gap", "broken_seq": seq}
            if r["prev_hash"] != expected_prev:
                return {"valid": False, "length": len(rows), "error": "prev_hash_mismatch", "broken_seq": seq}
            recomputed = _compute_entry_hash(
                seq, r["prev_hash"], r["event_type"], r["actor"], r["payload_json"], r["created_at_utc"]
            )
            if r["entry_hash"] != recomputed:
                return {"valid": False, "length": len(rows), "error": "entry_hash_mismatch", "broken_seq": seq}
            expected_prev = r["entry_hash"]
            expected_seq += 1
        return {"valid": True, "length": len(rows), "error": None, "broken_seq": None}

    def run_full_recovery(
        self,
        as_of: str,
        actor: str = "sre_bot",
        fail_after_step: str | None = None,
        stream_name: str = "main",
        stale_after_minutes: int = 120,
    ) -> dict:
        ts = normalize_utc(as_of)
        with self.db.transaction():
            reclaimed = self.worker.reclaim_expired_locks(ts)
            self.append_audit_event("locks.reclaimed", actor, reclaimed, created_at_utc=ts)
            if fail_after_step == "locks":
                raise RuntimeError("injected_failure_locks")

            recovered = self.worker.recover_stuck_manifests(ts, stale_after_minutes=stale_after_minutes)
            self.append_audit_event("manifests.recovered", actor, recovered, created_at_utc=ts)
            if fail_after_step == "manifests":
                raise RuntimeError("injected_failure_manifests")

            dlq_res = self.dlq.replay_dlq(stream_name=stream_name, as_of=ts)
            self.append_audit_event("dlq.replayed", actor, dlq_res, created_at_utc=ts)
            if fail_after_step == "dlq":
                raise RuntimeError("injected_failure_dlq")

            recon_res = self.recon.reconcile_fleet_and_parcels()
            self.append_audit_event("recon.checked", actor, recon_res, created_at_utc=ts)
            audit_valid = self.verify_audit_chain()["valid"]

        return {
            "reclaimed": reclaimed,
            "recovered": recovered,
            "dlq": dlq_res,
            "reconciliation": recon_res,
            "audit_valid": audit_valid,
        }
