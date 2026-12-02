
# Getting Started
You can run this repository either locally or in GitHub Codespaces. On macOS / local machines:

```bash
pip install -U pip uv
uv venv --python 3.10 .venv
source .venv/bin/activate
uv pip install --extra-index-url https://europe-west3-python.pkg.dev/rasa-releases/rasa-pro-python/simple rasa-pro
uv pip install -r requirements.txt
```

Create a file called `.env` containing your license key:
```
RASA_LICENSE=<the Rasa license key you received when creating your developer account>
```

---

## Installation
**Train the Rasa model**

   ```bash
   source .venv/bin/activate
   set -a && source .env && set +a
   rasa train
   ```

   > **Note:** When switching between `main` and `improve-typo-and-out-of-scope-handling` for testing, remember to run `rasa train` after switching branches so `models/` matches the checked-out branch.

---

## Running the Application

You can run the application in two ways:

### Option 1: Using the convenience script

```bash
./run.sh
```

This script will:

- Load `.env` and activate `.venv`
- Start the Rasa server with proper CORS settings on port 5005
- Start the Flask server (frontend) on port 3000 (avoiding macOS AirPlay Receiver on port 5000)
- Open `http://localhost:3000` in your browser
- Press `Ctrl+C` to stop both servers

### Option 2: Starting servers manually

1. **Start the Flask server**

   ```bash
   source .venv/bin/activate
   python app.py
   ```

2. **Start the Rasa server (in a separate terminal)**

   ```bash
   source .venv/bin/activate
   set -a && source .env && set +a
   rasa run --enable-api --cors "*"
   ```

   > **IMPORTANT**: The `--cors "*"` parameter is essential for the frontend to communicate with the Rasa API. Without it, you'll encounter CORS errors in your browser.

3. **Access the application**

   Open your browser and navigate to `http://localhost:3000` if running locally (or `<your-codespace-id-xxxxx>-3000.app.github.dev` in Codespaces).

---
