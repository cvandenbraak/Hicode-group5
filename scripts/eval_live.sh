#!/bin/bash
# Train, start Rasa + Flask, run synthetic eval suites, then stop the servers.
#
# Usage (from the repo root):
#   ./scripts/eval_live.sh <label> [suite ...]
#   ./scripts/eval_live.sh before baseline round4
#   ONLY=J01,M02 ./scripts/eval_live.sh rerun round4
#   SKIP_TRAIN=1 ./scripts/eval_live.sh after round4
#
# Results land in evaluations/synthetic_eval_<suite>_<label>.json and
# server logs in evaluations/logs/.
set -euo pipefail

LABEL="${1:-run}"
shift || true
SUITES=("$@")
if [ ${#SUITES[@]} -eq 0 ]; then
    SUITES=(baseline round4)
fi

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

PORT="${PORT:-3000}"
LOG_DIR="evaluations/logs"
mkdir -p "$LOG_DIR"

TMP_DIR="$(mktemp -d)"
EVAL_ENDPOINTS="$TMP_DIR/endpoints.eval.yml"
sed "s|db: rasa_trackers.db|db: $TMP_DIR/eval_trackers.db|" endpoints.yml > "$EVAL_ENDPOINTS"

cleanup() {
    kill "${FLASK_PID:-}" "${RASA_PID:-}" 2>/dev/null || true
    wait 2>/dev/null || true
    rm -rf "$TMP_DIR"
}
trap cleanup EXIT INT TERM

if [ -z "${SKIP_TRAIN:-}" ]; then
    echo "== rasa train"
    rasa train > "$LOG_DIR/train_${LABEL}.log" 2>&1 || { tail -40 "$LOG_DIR/train_${LABEL}.log"; exit 1; }
fi

echo "== starting rasa (isolated eval tracker DB)"
rasa run --enable-api --cors "*" --endpoints "$EVAL_ENDPOINTS" > "$LOG_DIR/rasa_${LABEL}.log" 2>&1 &
RASA_PID=$!
RASA_READY=0
for _ in $(seq 1 90); do
    if curl -sf http://localhost:5005/status >/dev/null 2>&1; then RASA_READY=1; break; fi
    if ! kill -0 "$RASA_PID" 2>/dev/null; then tail -40 "$LOG_DIR/rasa_${LABEL}.log"; exit 1; fi
    sleep 2
done
if [ "$RASA_READY" -ne 1 ]; then
    echo "Error: Rasa did not become ready in time."
    tail -40 "$LOG_DIR/rasa_${LABEL}.log"
    exit 1
fi

echo "== starting flask on $PORT"
PORT="$PORT" FLASK_DEBUG=0 python app.py > "$LOG_DIR/flask_${LABEL}.log" 2>&1 &
FLASK_PID=$!
for _ in $(seq 1 30); do
    if curl -sf "http://localhost:$PORT/api/check_rasa" >/dev/null 2>&1; then break; fi
    sleep 1
done

for suite in "${SUITES[@]}"; do
    echo "== suite $suite ($LABEL)"
    python scripts/run_synthetic_eval.py \
        --suite "$suite" \
        --base-url "http://localhost:$PORT" \
        --workers "${WORKERS:-4}" \
        ${ONLY:+--only "$ONLY"} \
        --out "evaluations/synthetic_eval_${suite}_${LABEL}.json"
done
