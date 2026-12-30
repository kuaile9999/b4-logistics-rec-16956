"""Idempotent DLQ replay, poison quarantine & monotonic checkpoints (reference)."""
from __future__ import annotations

import json

from .db import Database, is_strict_int, normalize_utc
from .manifest_store import ManifestStore

VALID_ACTIONS = {"add_parcels", "mark_stuck", "complete"}


class DlqReplayService:
    def __init__(self, db: Database, manifests: ManifestStore) -> None:
        self.db = db
        self.manifests = manifests

    def get_checkpoint(self, stream_name: str = "main") -> int:
        with self.db.lock:
            row = self.db.conn.execute(
                "SELECT last_seq FROM replay_checkpoints WHERE stream_name = ?",
                (stream_name,),
            ).fetchone()
        return int(row["last_seq"]) if row else 0

    def replay_dlq(
        self,
        stream_name: str = "main",
        as_of: str | None = None,
        raise_on_corrupt: bool = False,
    ) -> dict:
        ts = normalize_utc(as_of)
        replayed = 0
        duplicates = 0
        poisoned = 0
        with self.db.transaction() as conn:
            cur_cp_row = conn.execute(
                "SELECT last_seq FROM replay_checkpoints WHERE stream_name = ?",
                (stream_name,),
            ).fetchone()
            last_seq = int(cur_cp_row["last_seq"]) if cur_cp_row else 0
            orig_seq = last_seq

            events = conn.execute(
                "SELECT seq, idempotency_key, payload_json FROM dlq_events "
                "WHERE stream_name = ? AND seq > ? AND status = 'pending' ORDER BY seq ASC",
                (stream_name, last_seq),
            ).fetchall()

            for ev in events:
                seq = int(ev["seq"])
                ikey = ev["idempotency_key"]
                dup_row = conn.execute(
                    "SELECT 1 FROM processed_events WHERE idempotency_key = ?",
                    (ikey,),
                ).fetchone()
                if dup_row is not None:
                    conn.execute("UPDATE dlq_events SET status = 'duplicate' WHERE seq = ?", (seq,))
                    duplicates += 1
                    last_seq = max(last_seq, seq)
                    continue

                try:
                    payload = json.loads(ev["payload_json"])
                    if not isinstance(payload, dict):
                        raise ValueError("Payload must be a JSON object")
                    mid = payload.get("manifest_id")
                    action = payload.get("action")
                    if not mid or action not in VALID_ACTIONS:
                        raise ValueError("Missing manifest_id or unsupported action")
                    if action == "add_parcels":
                        delta = payload.get("delta_parcels")
                        if not is_strict_int(delta) or delta <= 0:
                            raise ValueError("delta_parcels must be positive integer")
                except (json.JSONDecodeError, ValueError) as exc:
                    if raise_on_corrupt:
                        raise ValueError(f"Corrupt DLQ event seq={seq}: {exc}") from exc
                    conn.execute("UPDATE dlq_events SET status = 'poison' WHERE seq = ?", (seq,))
                    poisoned += 1
                    last_seq = max(last_seq, seq)
                    continue

                manifest = self.manifests.get_manifest(mid)
                if action == "add_parcels":
                    delta = int(payload["delta_parcels"])
                    conn.execute(
                        "UPDATE manifests SET parcel_count = parcel_count + ?, updated_at_utc = ? WHERE id = ?",
                        (delta, ts, mid),
                    )
                    conn.execute(
                        "UPDATE parcel_ledger SET expected_parcels = expected_parcels + ?, actual_parcels = actual_parcels + ? WHERE manifest_id = ?",
                        (delta, delta, mid),
                    )
                elif action == "mark_stuck":
                    if manifest["status"] == "in_transit":
                        self.manifests.transition_manifest_status(mid, "stuck", updated_at=ts)
                elif action == "complete":
                    if manifest["status"] == "in_transit":
                        self.manifests.transition_manifest_status(mid, "completed", updated_at=ts)

                conn.execute(
                    "INSERT INTO processed_events (idempotency_key, processed_at_utc) VALUES (?, ?)",
                    (ikey, ts),
                )
                conn.execute("UPDATE dlq_events SET status = 'replayed' WHERE seq = ?", (seq,))
                replayed += 1
                last_seq = max(last_seq, seq)

            new_seq = max(orig_seq, last_seq)
            conn.execute(
                "INSERT INTO replay_checkpoints (stream_name, last_seq, updated_at_utc) VALUES (?, ?, ?) "
                "ON CONFLICT(stream_name) DO UPDATE SET last_seq = MAX(last_seq, excluded.last_seq), updated_at_utc = excluded.updated_at_utc",
                (stream_name, new_seq, ts),
            )
        return {
            "stream_name": stream_name,
            "replayed": replayed,
            "duplicates": duplicates,
            "poisoned": poisoned,
            "checkpoint_seq": self.get_checkpoint(stream_name),
        }
