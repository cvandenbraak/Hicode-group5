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

TMP_DIR="$(mktemp -d)"
EVAL_ENDPOINTS="$TMP_DIR/endpoints.e2e.yml"
TMP_COV="$TMP_DIR/e2e_coverage"
mkdir -p "$TMP_COV"
sed "s|db: rasa_trackers.db|db: $TMP_DIR/e2e_trackers.db|" endpoints.yml > "$EVAL_ENDPOINTS"

cleanup() {
    rm -rf "$TMP_DIR"
}
trap cleanup EXIT

if [ -z "${SKIP_TRAIN:-}" ]; then
    echo "== rasa train"
    rasa train
fi

echo "== rasa test e2e ($TEST_PATH)"
rasa test e2e \
    --endpoints "$EVAL_ENDPOINTS" \
    --coverage-report \
    --coverage-output-path "$TMP_COV" \
    --e2e-results "$TMP_DIR/e2e_results.yml" \
    "$TEST_PATH"

# Only replace committed evaluation artefacts after a successful run.
rm -rf evaluations/e2e_coverage evaluations/e2e_results_failed.yml evaluations/e2e_results_passed.yml
mkdir -p evaluations/e2e_coverage
cp -R "$TMP_COV/." evaluations/e2e_coverage/
[ -f "$TMP_DIR/e2e_results_passed.yml" ] && cp "$TMP_DIR/e2e_results_passed.yml" evaluations/e2e_results_passed.yml
[ -f "$TMP_DIR/e2e_results_failed.yml" ] && cp "$TMP_DIR/e2e_results_failed.yml" evaluations/e2e_results_failed.yml
