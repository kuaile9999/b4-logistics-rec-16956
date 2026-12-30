# Milestone Breakdown & Dependency Graph (`b4_logistics_rec_16956`)

```mermaid
flowchart TD
    M0["Baseline v1: Broken Logistics State (2 orphan locks, 3 stuck manifests, 6 DLQ events)"] --> M1["M1: Manifest Guards & Status FSM (manifest_store.py)"]
    M1 --> M2["M2: UTC Lease Reclamation & Stuck Manifest Recovery (dispatch_worker.py)"]
    M2 --> M3["M3: Idempotent DLQ Replay, Quarantine & Checkpoints (dlq_replay.py)"]
    M3 --> M4["M4: Fleet Capacity & Parcel Conservation Parity (recon_checker.py)"]
    M4 --> M5["M5: Atomic Full Recovery & SHA-256 Audit Chain (incident_ctl.py + db.py)"]
```

| Milestone | Scope | Depends On | Checkpoint | Target Criteria |
| :--- | :--- | :--- | :--- | :--- |
| **M1** | Positive weight/parcel validation + strict `ALLOWED_MANIFEST_TRANSITIONS` FSM | Baseline | `milestones/checkpoints/check_m1.py` | Negative weight rejected; invalid FSM transitions rejected |
| **M2** | UTC-normalized lease expiry, orphan lock reclamation, stuck manifest recovery | M1 | `milestones/checkpoints/check_m2.py` | Reclaims 2 expired locks restoring capacity; recovers 3 stuck manifests |
| **M3** | Concurrent-safe idempotent DLQ replay, poison quarantine, monotonic checkpoint | M2 | `milestones/checkpoints/check_m3.py` | Zero duplicate replays; corrupt payload quarantined/raised |
| **M4** | Exact per-vehicle capacity & non-cancelled parcel conservation reconciliation | M3 | `milestones/checkpoints/check_m4.py` | `parity_ok=False` before recovery, `True` after recovery |
| **M5** | Atomic `run_full_recovery` rollback + SHA-256 hash-chained `audit_events` | M4 | `milestones/checkpoints/check_m5.py` | Mid-flight failure leaves DB untouched; tamper detected |
