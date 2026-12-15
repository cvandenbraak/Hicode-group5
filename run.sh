#!/bin/bash
set -e

# Load environment variables from .env if present (e.g. RASA_LICENSE, PORT)
if [ -f ".env" ]; then
    set -a
    # shellcheck disable=SC1091
    source .env
    set +a
fi

PORT="${PORT:-3000}"

# Function to stop background processes on exit
cleanup() {
    echo "Stopping servers..."
    kill "${FLASK_PID:-}" "${RASA_PID:-}" 2>/dev/null || true
    exit 0
}

trap cleanup INT TERM

# Activate virtual environment if it exists (.venv preferred, fallback to venv)
if [ -d ".venv" ]; then
    echo "Activating .venv..."
    # shellcheck disable=SC1091
    source .venv/bin/activate
elif [ -d "venv" ]; then
    echo "Activating venv..."
    # shellcheck disable=SC1091
    source venv/bin/activate
fi

if ! command -v rasa &> /dev/null; then
    echo "Rasa is not installed. Run: uv pip install --extra-index-url https://europe-west3-python.pkg.dev/rasa-releases/rasa-pro-python/simple rasa-pro"
    exit 1
fi

if [ -z "${RASA_LICENSE:-}" ]; then
    echo "Error: RASA_LICENSE is not set. Add RASA_LICENSE=<your-key> to .env or export it."
    exit 1
fi

if [ ! -d "models" ] || [ -z "$(ls -A models 2>/dev/null)" ]; then
    echo "No trained model found in models/. Running 'rasa train' first..."
    rasa train
fi

# Start Rasa server in background with explicit CORS settings
echo "Starting Rasa server with CORS enabled on port 5005..."
rasa run --enable-api --cors "*" &
RASA_PID=$!

# Wait for Rasa server to become ready (up to 60s)
echo "Waiting for Rasa server..."
RASA_READY=0
for _ in $(seq 1 30); do
    if ! kill -0 "$RASA_PID" 2>/dev/null; then
        echo "Rasa server exited unexpectedly."
        exit 1
    fi
    if curl -sf http://localhost:5005/version >/dev/null 2>&1; then
        RASA_READY=1
        break
    fi
    sleep 2
done

if [ "$RASA_READY" -ne 1 ]; then
    echo "Error: Rasa server did not become ready within 60 seconds. Check the Rasa output above."
    kill "$RASA_PID" 2>/dev/null || true
    exit 1
fi

# Start Flask frontend server (default port 3000 avoids macOS AirPlay on port 5000)
echo "Starting Flask server on port $PORT..."
FLASK_DEBUG="${FLASK_DEBUG:-0}" python app.py &
FLASK_PID=$!

echo "Chatbot servers are running!"
echo "Access the application at http://localhost:$PORT"
echo "Press Ctrl+C to stop both servers."

wait
