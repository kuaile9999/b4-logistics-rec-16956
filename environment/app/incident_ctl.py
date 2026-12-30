"""Atomic incident recovery controller & SHA-256 hash-chained audit trail (baseline v1 — stubs)."""
from __future__ import annotations

from .db import Database
from .dispatch_worker import DispatchWorker
from .dlq_replay import DlqReplayService
from .manifest_store import ManifestStore
from .recon_checker import ReconChecker

GENESIS_HASH = "0" * 64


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
        raise NotImplementedError("Audit chain append not implemented")

    def verify_audit_chain(self) -> dict:
        raise NotImplementedError("Audit chain verification not implemented")

    def run_full_recovery(
        self,
        as_of: str,
        actor: str = "sre_bot",
        fail_after_step: str | None = None,
        stream_name: str = "main",
        stale_after_minutes: int = 120,
    ) -> dict:
        raise NotImplementedError("Atomic full recovery not implemented")
