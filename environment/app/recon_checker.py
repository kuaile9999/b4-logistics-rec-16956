"""Fleet capacity & parcel conservation reconciler (baseline v1 — stub)."""
from __future__ import annotations

from .db import Database


class ReconChecker:
    def __init__(self, db: Database) -> None:
        self.db = db

    def reconcile_fleet_and_parcels(self) -> dict:
        raise NotImplementedError("Parity reconciler not implemented")
