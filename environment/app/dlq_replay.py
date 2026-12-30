"""Idempotent DLQ replay, poison quarantine & monotonic checkpoints (baseline v1 — stubs)."""
from __future__ import annotations

from .db import Database
from .manifest_store import ManifestStore


class DlqReplayService:
    def __init__(self, db: Database, manifests: ManifestStore) -> None:
        self.db = db
        self.manifests = manifests

    def get_checkpoint(self, stream_name: str = "main") -> int:
        raise NotImplementedError("Checkpoint reader not implemented")

    def replay_dlq(
        self,
        stream_name: str = "main",
        as_of: str | None = None,
        raise_on_corrupt: bool = False,
    ) -> dict:
        raise NotImplementedError("Idempotent DLQ replay not implemented")
