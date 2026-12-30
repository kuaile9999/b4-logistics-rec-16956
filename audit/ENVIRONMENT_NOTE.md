# Environment Execution Note

- **Target Harbor Image**: `environment/Dockerfile` pins `python:3.11.11-slim` with `pytest==8.3.4` (runtime uses Python stdlib only: `sqlite3`, `hashlib`, `json`, `threading`, `datetime`, `unittest`).
- **Host Verification Runtime**: Executed natively on Android 16 (`aarch64`) with **`Python 3.14.10`** (`docker_available: false`; no local Docker daemon on the mobile host).
- **Python 3.11 Syntax Compatibility**: `audit/verify_anticheat.py` parses every `.py` file using `ast.parse(..., feature_version=(3, 11))` to guarantee zero Python 3.12+–only syntax.
- **Docker CI Script**: `ci/verify_docker.sh` and `ci/github_actions_verify.yml` run the full build/baseline/solution/checkpoint/mutation/anti-cheat suite inside `python:3.11.11-slim` on any Linux Docker host or GitHub Actions runner. (Kept under `ci/` because the publishing PAT carries `public_repo` without `workflow` scope.)
- **Token Telemetry**: `milestones/run_metrics.json` records real ISO-8601 UTC start/end timestamps and wall durations; token counts are honestly marked `"unavailable_from_local_runner"`.
