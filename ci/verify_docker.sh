#!/usr/bin/env bash
set -euo pipefail

IMAGE_TAG="${1:-b4-logistics-rec-16956:ci}"
PKG_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "[verify_docker.sh] Building ${IMAGE_TAG} from environment/Dockerfile"
docker build -t "${IMAGE_TAG}" "${PKG_ROOT}/environment"

echo "[verify_docker.sh] Running baseline check (expected non-zero exit for unsolved baseline)"
set +e
docker run --rm -v "${PKG_ROOT}/tests:/tests:ro" -e ROUTERECOVER_TEST_ROOT=/workspace "${IMAGE_TAG}" \
  python3 -B -m unittest discover -s /tests -v
BASE_RC=$?
set -e
echo "[verify_docker.sh] Baseline exit code: ${BASE_RC}"
test "${BASE_RC}" -ne 0

echo "[verify_docker.sh] Applying reference solution and running 40/40 tests + M1-M5 checkpoints"
docker run --rm \
  -v "${PKG_ROOT}/solution:/solution:ro" \
  -v "${PKG_ROOT}/tests:/tests:ro" \
  -v "${PKG_ROOT}/milestones:/milestones:ro" \
  -e ROUTERECOVER_TEST_ROOT=/workspace \
  "${IMAGE_TAG}" bash -lc '
    set -euo pipefail
    bash /solution/solve.sh /workspace/app
    python3 -B -m unittest discover -s /tests -v
    for i in 1 2 3 4 5; do
      python3 -B "/milestones/checkpoints/check_m${i}.py"
    done
  '
echo "[verify_docker.sh] ALL DOCKER CHECKS PASSED"
