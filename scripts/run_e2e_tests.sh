#!/bin/bash
# Train (unless SKIP_TRAIN=1) and run the native Rasa Pro E2E test suite with
# flow & command coverage reporting.
#
# Usage (from the repo root):
#   ./scripts/run_e2e_tests.sh
#   SKIP_TRAIN=1 ./scripts/run_e2e_tests.sh
#   SKIP_TRAIN=1 ./scripts/run_e2e_tests.sh tests/e2e_test_cases.yml
set -euo pipefail

TEST_PATH="${1:-tests/e2e_test_cases.yml}"

if [ -f ".env" ]; then
    set -a
    # shellcheck disable=SC1091
    source .env
    set +a
fi
if [ -d ".venv" ]; then
    # shellcheck disable=SC1091
    source .venv/bin/activate
fi

rm -rf evaluations/e2e_coverage evaluations/e2e_results_failed.yml evaluations/e2e_results_passed.yml
mkdir -p evaluations/e2e_coverage

# Start from a clean tracker DB so previous sessions never interfere.
rm -f rasa_trackers.db

cleanup() {
    rm -f rasa_trackers.db
}
trap cleanup EXIT

if [ -z "${SKIP_TRAIN:-}" ]; then
    echo "== rasa train"
    rasa train
fi

echo "== rasa test e2e ($TEST_PATH)"
rasa test e2e \
    --endpoints endpoints.yml \
    --coverage-report \
    --coverage-output-path evaluations/e2e_coverage \
    --e2e-results evaluations/e2e_results.yml \
    "$TEST_PATH"
