# RouteRecover — Logistics Incident Diagnosis & Atomic Recovery

You are the on-call SRE/backend engineer for **RouteRecover**, a Python/SQLite logistics dispatch engine inside `app/`.
The synthetic database seeded by `seed_data.py` starts in a **degraded incident state** with **3 coupled failures**:
1. **Expired orphaned capacity locks**: 2 active locks (`LOCK-ORPHAN-1`, `LOCK-ORPHAN-2`) have expired UTC leases and still tie up `vehicles.reserved_kg`, causing real capacity drift against non-expired locks + active manifests.
2. **Stuck in-transit manifests**: 3 manifests (`MAN-STUCK-1`, `MAN-STUCK-2`, `MAN-STUCK-3`) have remained in `status='in_transit'` past the stale threshold (`>= 120` minutes before `as_of`).
3. **DLQ webhook replay backlog**: 6 events (`dlq_events`, seq 1..6) contain 3 valid status/parcel-update events, **2 duplicate** `idempotency_key` deliveries, and **1 corrupt poison payload** (`invalid JSON`).

Upgrade the 5 coupled modules using **Python standard library only** (compatible with Python 3.11+) while preserving legacy v1 `manifest_store.py` return keys. Do **not** modify `seed_data.py`.

## Existing Layout (`app/`)
- `db.py` — `Database(path)` wrapping SQLite (`WAL`, `foreign_keys=ON`, `busy_timeout=5000`, `RLock`, `transaction()` using `BEGIN IMMEDIATE`).
- `seed_data.py` — `seed_database(db)` seeds 6 hubs, 6 vehicles, 12 manifests (incl. 3 stuck), 5 locks (incl. 2 expired orphans), 6 DLQ events, and `parcel_ledger` rows.
- `manifest_store.py` — `ManifestStore(db)`
- `dispatch_worker.py` — `DispatchWorker(db, manifests)`
- `dlq_replay.py` — `DlqReplayService(db, manifests)`
- `recon_checker.py` — `ReconChecker(db)`
- `incident_ctl.py` — `IncidentController(db, manifests, worker, dlq, recon)`

All timestamps accept ISO-8601 strings with explicit timezone offsets (`+08:00`, `-05:00`, `Z`, `+00:00`) and MUST be normalized to canonical UTC (`YYYY-MM-DDTHH:MM:SSZ`). Naive timestamps without timezone offsets raise `ValueError`. All integer checks must reject `bool` (`isinstance(x, int) and not isinstance(x, bool)`).

---

## Module 1 — `manifest_store.py` (`ManifestStore`)
Allowed transitions (`ALLOWED_MANIFEST_TRANSITIONS`):
- `"pending"` → `{"in_transit", "cancelled"}`
- `"in_transit"` → `{"completed", "stuck"}`
- `"stuck"` → `{"in_transit", "cancelled"}`
- `"completed"` → `set()` (terminal)
- `"cancelled"` → `set()` (terminal)

Methods:
- `get_manifest(manifest_id: str) -> dict` — exact keys: `id`, `origin_hub`, `dest_hub`, `vehicle_id`, `weight_kg`, `parcel_count`, `status`, `updated_at_utc` (raises `ValueError` if unknown).
- `list_manifests(status: str | None = None) -> list[dict]` — ordered by `id`.
- `create_manifest_v1(origin_hub, dest_hub, vehicle_id, weight_kg, parcel_count, manifest_id=None, updated_at=None) -> dict`:
  - Enforce `weight_kg` and `parcel_count` are strict positive integers (`> 0`).
  - Enforce `origin_hub` and `dest_hub` exist in `hubs`, and `vehicle_id` exists in `vehicles`.
  - Normalize `updated_at` to UTC.
  - Insert manifest with `status="pending"` and corresponding `parcel_ledger` row (`expected_parcels=parcel_count, actual_parcels=parcel_count, status='active'`).
  - Return `get_manifest(mid)`.
- `transition_manifest_status(manifest_id: str, new_status: str, updated_at: str | None = None) -> dict`:
  - Validate manifest exists and `new_status in ALLOWED_MANIFEST_TRANSITIONS[current_status]` (raise `ValueError` otherwise).
  - Normalize `updated_at` to UTC. Update `manifests.status` and `updated_at_utc`.
  - If transitioning to `"cancelled"`, mark `parcel_ledger.status = 'cancelled'` for that manifest.
  - Return updated manifest dict.

---

## Module 2 — `dispatch_worker.py` (`DispatchWorker`)
- `acquire_lock(vehicle_id: str, manifest_id: str, weight_kg: int, lease_expires_at: str, lock_id: str | None = None) -> dict`:
  - Validate `weight_kg` strict positive int, vehicle exists, manifest exists, normalize `lease_expires_at` to UTC.
  - Atomically inside `db.transaction()` check `reserved_kg + weight_kg <= capacity_kg` (raise `ValueError` if insufficient).
  - Insert `capacity_locks` row (`status='active'`), increment `vehicles.reserved_kg += weight_kg`.
  - Return `{"id", "vehicle_id", "manifest_id", "weight_kg", "lease_expires_at_utc", "status"}`.
- `reclaim_expired_locks(as_of: str) -> dict`:
  - Normalize `as_of` to UTC (`as_of_utc`).
  - Atomically find all `capacity_locks` with `status='active'` and `lease_expires_at_utc <= as_of_utc`.
  - Mark each `'released'`, subtract its `weight_kg` from `vehicles.reserved_kg` (clamped safely at `>= 0` — never negative), and return `{"reclaimed_ids": [...], "released_weight_kg": int, "count": int}`.
- `recover_stuck_manifests(as_of: str, stale_after_minutes: int = 120) -> dict`:
  - Normalize `as_of` to UTC; validate `stale_after_minutes` strict non-negative int.
  - Find all manifests with `status='in_transit'` whose `updated_at_utc <= as_of_utc - timedelta(minutes=stale_after_minutes)`.
  - Mark them `'stuck'` (via `manifests.transition_manifest_status`), returning `{"recovered_ids": [...], "count": int}`.

---

## Module 3 — `dlq_replay.py` (`DlqReplayService`)
- `get_checkpoint(stream_name: str = "main") -> int`:
  - Return `last_seq` from `replay_checkpoints` (default `0` if absent).
- `replay_dlq(stream_name: str = "main", as_of: str | None = None, raise_on_corrupt: bool = False) -> dict`:
  - Normalize `as_of` to UTC.
  - Inside `db.transaction()` (thread-safe under 12+ concurrent threads):
    - Fetch `dlq_events` for `stream_name` with `seq > last_seq` and `status='pending'` ordered by `seq ASC`.
    - For each event:
      - If `idempotency_key` already exists in `processed_events`: mark event `status='duplicate'`, increment `duplicates`, advance `last_seq = max(last_seq, seq)`.
      - Else try parsing `payload_json`:
        - If invalid JSON, missing required fields (`manifest_id`, `action`), or unsupported `action` (valid: `"add_parcels"`, `"mark_stuck"`, `"complete"`):
          - If `raise_on_corrupt=True`, raise `ValueError(f"Corrupt DLQ event seq={seq}")` (rolling back the transaction!).
          - Otherwise mark event `status='poison'`, increment `poisoned`, advance `last_seq = max(last_seq, seq)`.
        - If valid:
          - Apply effect inside the transaction (`"add_parcels"` adds positive int `delta_parcels` to both `manifests.parcel_count` and `parcel_ledger.actual_parcels` & `expected_parcels`; `"mark_stuck"` transitions `in_transit -> stuck` if currently `in_transit`; `"complete"` transitions `in_transit -> completed` if currently `in_transit`).
          - Insert `idempotency_key` into `processed_events`, mark event `status='replayed'`, increment `replayed`, advance `last_seq = max(last_seq, seq)`.
    - Persist `replay_checkpoints(stream_name, last_seq)` monotonically (never regress `last_seq`!).
  - Return `{"stream_name", "replayed": int, "duplicates": int, "poisoned": int, "checkpoint_seq": int}`.

---

## Module 4 — `recon_checker.py` (`ReconChecker`)
- `reconcile_fleet_and_parcels() -> dict`:
  - Check **per-vehicle capacity parity**: for each vehicle, expected `reserved_kg` equals `SUM(weight_kg)` of `capacity_locks` with `status='active'` for that vehicle. Any mismatch is recorded in `capacity_mismatches`.
  - Check **parcel conservation parity**: for each manifest in `parcel_ledger` with `status='active'`, expected `actual_parcels == expected_parcels == manifests.parcel_count`. Also ensure `total_expected_parcels == total_actual_parcels` across active manifests. Any mismatch is recorded in `parcel_mismatches`.
  - `parity_ok = (len(capacity_mismatches) == 0 and len(parcel_mismatches) == 0 and total_expected_parcels == total_actual_parcels)`.
  - Return `{"parity_ok": bool, "capacity_mismatches": [...], "parcel_mismatches": [...], "total_expected_parcels": int, "total_actual_parcels": int}`.

---

## Module 5 — `incident_ctl.py` (`IncidentController`)
Uses SHA-256 hash chaining on `audit_events` with genesis `prev_hash = "0" * 64`:
`entry_hash = sha256(f"{seq}|{prev_hash}|{event_type}|{actor}|{canonical_payload_json}|{created_at_utc}".encode("utf-8")).hexdigest()`
where `canonical_payload_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))`.

- `append_audit_event(event_type: str, actor: str, payload: dict, created_at_utc: str | None = None) -> dict`.
- `verify_audit_chain() -> dict` — returns `{"valid": True, "length": n, "error": None, "broken_seq": None}` when intact, else `{"valid": False, "length": n, "error": "<reason>", "broken_seq": seq}`.
- `run_full_recovery(as_of: str, actor: str = "sre_bot", fail_after_step: str | None = None, stream_name: str = "main", stale_after_minutes: int = 120) -> dict`:
  - Execute **atomically** in a single savepoint-reentrant `db.transaction()`:
    1. `reclaimed = self.worker.reclaim_expired_locks(as_of)` + append `locks.reclaimed` audit event. If `fail_after_step == "locks"`, raise `RuntimeError("injected_failure_locks")`.
    2. `recovered = self.worker.recover_stuck_manifests(as_of, stale_after_minutes=stale_after_minutes)` + append `manifests.recovered` audit event. If `fail_after_step == "manifests"`, raise `RuntimeError("injected_failure_manifests")`.
    3. `dlq_res = self.dlq.replay_dlq(stream_name=stream_name, as_of=as_of)` + append `dlq.replayed` audit event. If `fail_after_step == "dlq"`, raise `RuntimeError("injected_failure_dlq")`.
    4. `recon_res = self.recon.reconcile_fleet_and_parcels()` + append `recon.checked` audit event.
  - Any injected or runtime exception rolls back **all** steps including audit events!
  - Return `{"reclaimed": reclaimed, "recovered": recovered, "dlq": dlq_res, "reconciliation": recon_res, "audit_valid": self.verify_audit_chain()["valid"]}`.
