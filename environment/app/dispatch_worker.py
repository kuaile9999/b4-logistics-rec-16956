"""Dispatch worker: capacity leases, orphan lock reclamation & stuck manifest recovery (baseline v1 — stubs)."""
from __future__ import annotations

from .db import Database
from .manifest_store import ManifestStore


class DispatchWorker:
    def __init__(self, db: Database, manifests: ManifestStore) -> None:
        self.db = db
        self.manifests = manifests

    def acquire_lock(
        self,
        vehicle_id: str,
        manifest_id: str,
        weight_kg: int,
        lease_expires_at: str,
        lock_id: str | None = None,
    ) -> dict:
        raise NotImplementedError("UTC capacity lease acquisition not implemented")

    def reclaim_expired_locks(self, as_of: str) -> dict:
        raise NotImplementedError("Expired orphan lock reclamation not implemented")

    def recover_stuck_manifests(self, as_of: str, stale_after_minutes: int = 120) -> dict:
        raise NotImplementedError("Stuck manifest recovery not implemented")
