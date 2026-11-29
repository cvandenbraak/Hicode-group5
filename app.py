import json
import logging
import os
import uuid
from dotenv import load_dotenv
from flask import Flask, send_from_directory, request, jsonify
from flask_cors import CORS
import requests
from requests.exceptions import RequestException

load_dotenv()

# Setup logging
logging.basicConfig(level=logging.INFO,
                    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Initialize Flask app
app = Flask(__name__, static_folder='frontend')

CORS(app, resources={r"/*": {"origins": "*"}})

# Default Rasa server URL
DEFAULT_RASA_URL = 'http://localhost:5005/webhooks/rest/webhook'


def _get_rasa_base_url():
    return os.environ.get('RASA_BASE_URL', 'http://localhost:5005').rstrip('/')


def _resolve_sender_id(data, context):
    sender_id = (
        (data or {}).get('sender_id')
        or (context or {}).get('session_id')
        or str(uuid.uuid4())
    )
    return str(sender_id)


# Serve frontend files
@app.route('/', defaults={'path': ''})
@app.route('/<path:path>')
def serve_static(path):
    if path and os.path.exists(os.path.join(app.static_folder, path)):
        return send_from_directory(app.static_folder, path)
    return send_from_directory(app.static_folder, 'index.html')


@app.route('/api/check_rasa', methods=['GET'])
def check_rasa():
    rasa_url = os.environ.get('RASA_URL_BASE', _get_rasa_base_url())
    try:
        # Try to connect to the server's health endpoint
        response = requests.get(f"{rasa_url}/version", timeout=3)
        if response.ok:
            return jsonify({"status": "available", "version": response.json()})
        else:
            return jsonify({"status": "unavailable", "reason": "API responded with error"}), 503
    except RequestException as e:
        logger.error(f"Failed to connect to Rasa server: {str(e)}")
        return jsonify({"status": "unavailable", "reason": str(e)}), 503


# Handle Rasa messages
@app.route('/api/send_message', methods=['POST'])
def send_message():
    data = request.get_json(silent=True) or {}
    message = data.get('message')
    context = data.get('context') or {}
    sender_id = _resolve_sender_id(data, context)

    rasa_url = os.environ.get('RASA_URL', DEFAULT_RASA_URL)
    payload = {
        "sender": sender_id,
        "message": message,
        "metadata": {"session_id": sender_id}
    }

    try:
        response = requests.post(rasa_url, json=payload, timeout=30)
        response.raise_for_status()
        rasa_data = response.json()
        result = process_rasa_response(rasa_data, {"session_id": sender_id})
        result["sender_id"] = sender_id
        return jsonify(result)
    except RequestException as e:
        error_message = f"Error communicating with Rasa server: {str(e)}"
        logger.error(error_message)
        return jsonify({
            "error": error_message,
            "sender_id": sender_id,
            "context": {"session_id": sender_id},
            "messages": [{"text": "I'm sorry, I encountered an error processing your request. Please try again later."}]
        }), 500


@app.route('/api/reset_session', methods=['POST'])
def reset_session():
    data = request.get_json(silent=True) or {}
    old_sender_id = data.get('sender_id')
    new_sender_id = str(uuid.uuid4())

    if old_sender_id:
        rasa_url = os.environ.get('RASA_URL', DEFAULT_RASA_URL)
        try:
            requests.post(
                rasa_url,
                json={"sender": str(old_sender_id), "message": "/restart"},
                timeout=5,
            )
        except RequestException as e:
            logger.warning(f"Could not send /restart for session {old_sender_id}: {e}")

    return jsonify({"sender_id": new_sender_id})


def process_rasa_response(response, original_context):
    result = {
        "messages": [],
        "context": {**original_context},
        "actions": []
    }

    if not response or len(response) == 0:
        result["messages"].append(
            {"text": "I didn't receive a proper response. Please try again."})
        return result

    for item in response:
        if item.get("text"):
            result["messages"].append({"text": item["text"]})
            
        # Check for json_message format which is used by newer Rasa SDK
        if item.get("json_message"):
            json_data = item["json_message"]
            
            # Extract action information
            if json_data.get("action"):
                action = json_data["action"]
                result["actions"].append(action)
            
            # Update context with any new information
            if json_data.get("context"):
                result["context"].update(json_data["context"])
                
            # Continue processing other parts of the message
            continue

        # Handle legacy custom format
        if item.get("custom"):
            custom_data = item["custom"]
            if isinstance(custom_data, str):
                try:
                    custom_data = json.loads(custom_data)
                except json.JSONDecodeError:
                    logger.warning(
                        f"Failed to decode custom JSON: {custom_data}")
                    continue

            if custom_data.get("action"):
                result["actions"].append(custom_data["action"])
                
            if custom_data.get("context"):
                result["context"].update(custom_data["context"])

        if item.get("image"):
            result["messages"].append({"type": "image", "url": item["image"]})

        if item.get("buttons"):
            last_message = result["messages"][-1] if result["messages"] else {
                "text": ""}
            last_message["buttons"] = item["buttons"]
            if not result["messages"] or result["messages"][-1] != last_message:
                result["messages"].append(last_message)

    return result

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 3000))
    logger.info(f"Chatbot server running on http://localhost:{port}")
    logger.info("To use with Rasa, make sure to start the Rasa server with:")
    logger.info("  - rasa run --enable-api --cors \"*\"")
    app.run(debug=True, port=port)
