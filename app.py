import json
import logging
import os
import re
import uuid
from dotenv import load_dotenv
from flask import Flask, send_from_directory, request, jsonify
from flask_cors import CORS
import requests
from requests.exceptions import RequestException

from multimodal import (
    MAX_IMAGE_BYTES,
    MAX_RASA_MESSAGE_CHARS,
    analyze_screenshot,
    condense_text_for_rasa,
    get_multimodal_status,
    is_generic_screenshot_prompt,
)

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

MULTIMODAL_LETTER_SUGGESTIONS = [
    {"title": "What actions must I take?", "payload": "What actions do I need to take for this letter?"},
    {"title": "Can I get tax remission?", "payload": "Can I get tax remission if my income is low?"},
    {"title": "Explain a term from this letter", "payload": "There's a Dutch word in this letter I don't understand"},
    {"title": "Ask about another topic", "payload": "What can you do?"},
]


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
    multimodal_status = get_multimodal_status()
    try:
        # Try to connect to the server's health endpoint
        response = requests.get(f"{rasa_url}/version", timeout=3)
        if response.ok:
            return jsonify({
                "status": "available",
                "version": response.json(),
                "multimodal": multimodal_status,
            })
        else:
            return jsonify({
                "status": "unavailable",
                "reason": "API responded with error",
                "multimodal": multimodal_status,
            }), 503
    except RequestException as e:
        logger.error(f"Failed to connect to Rasa server: {str(e)}")
        return jsonify({
            "status": "unavailable",
            "reason": str(e),
            "multimodal": multimodal_status,
        }), 503


def _post_to_rasa(sender_id, message, timeout=30):
    rasa_url = os.environ.get('RASA_URL', DEFAULT_RASA_URL)
    payload = {
        "sender": sender_id,
        "message": message,
        "metadata": {"session_id": sender_id},
    }
    response = requests.post(rasa_url, json=payload, timeout=timeout)
    response.raise_for_status()
    return response.json()


def _sync_letter_slot_to_rasa(sender_id, extracted_text):
    """Store uploaded screenshot text into Rasa's letter_content slot so follow-ups have context."""
    rasa_base = os.environ.get('RASA_URL_BASE', _get_rasa_base_url())
    try:
        requests.post(
            f"{rasa_base}/conversations/{sender_id}/tracker/events",
            json=[
                {"event": "slot", "name": "letter_content", "value": extracted_text[:4000]},
                {"event": "slot", "name": "uploaded_letter_text", "value": extracted_text[:4000]},
            ],
            timeout=5,
        )
    except RequestException as exc:
        logger.debug("Could not sync letter_content slot to Rasa: %s", exc)


def _local_letter_fallback(extracted_text):
    """Analyze the full untruncated OCR text with SettleNL's glossary, sender, amounts, dates & next steps."""
    try:
        from actions.content import explain_letter  # lazy import
        return explain_letter(extracted_text)
    except Exception as exc:
        logger.debug("Local letter fallback unavailable: %s", exc)
        return None


@app.route('/api/send_multimodal', methods=['POST'])
def send_multimodal():
    if 'image' not in request.files:
        return jsonify({
            "error": "No image file provided.",
            "messages": [{"text": "Please attach or paste a screenshot before sending."}],
        }), 400

    image_file = request.files['image']
    user_message = (request.form.get('message') or '').strip()
    raw_context = request.form.get('context')
    try:
        context = json.loads(raw_context) if raw_context else {}
    except json.JSONDecodeError:
        context = {}

    sender_id = _resolve_sender_id(
        {"sender_id": request.form.get('sender_id')},
        context,
    )

    raw_bytes = image_file.read(MAX_IMAGE_BYTES + 1)
    if len(raw_bytes) > MAX_IMAGE_BYTES:
        return jsonify({
            "error": "Image too large",
            "sender_id": sender_id,
            "context": {"session_id": sender_id},
            "messages": [{"text": "That image is larger than 10 MB. Please upload a smaller screenshot."}],
        }), 413

    try:
        analysis = analyze_screenshot(raw_bytes, user_message=user_message)
    except ValueError as exc:
        return jsonify({
            "error": str(exc),
            "sender_id": sender_id,
            "context": {"session_id": sender_id},
            "messages": [{"text": f"I couldn't open that image: {exc}"}],
        }), 400
    except Exception as exc:
        logger.exception("Screenshot analysis failed")
        return jsonify({
            "error": str(exc),
            "sender_id": sender_id,
            "context": {"session_id": sender_id},
            "messages": [{
                "text": (
                    "Sorry, I couldn't analyze that screenshot right now. "
                    "You can also copy and paste the text directly into the chat."
                )
            }],
        }), 500

    multimodal_meta = {
        "mode": analysis["mode"],
        "provider": analysis["provider"],
        "label": analysis.get("label"),
        "extracted_text": analysis.get("extracted_text", ""),
    }

    # Path 1: Vision LLM answered directly
    if analysis.get("direct_answer"):
        return jsonify({
            "messages": [{"text": analysis["direct_answer"], "buttons": MULTIMODAL_LETTER_SUGGESTIONS}],
            "suggestions": MULTIMODAL_LETTER_SUGGESTIONS,
            "context": {"session_id": sender_id},
            "actions": [],
            "sender_id": sender_id,
            "multimodal": multimodal_meta,
        })

    # Path 2: Local OCR -> Rasa
    extracted_text = (analysis.get("extracted_text") or "").strip()
    if not extracted_text:
        return jsonify({
            "messages": [{
                "text": (
                    "I couldn't read any text from that screenshot using local OCR. "
                    "Try a clearer crop with readable text — or add a `GEMINI_API_KEY` or "
                    "`OPENAI_API_KEY` in `.env` to enable full Vision AI analysis for non-text images."
                )
            }],
            "context": {"session_id": sender_id},
            "actions": [],
            "sender_id": sender_id,
            "multimodal": multimodal_meta,
        })

    # Always store the full OCR text in Rasa's letter_content slot so follow-up questions
    # like "which actions must I take based on the letter?" work across turns.
    _sync_letter_slot_to_rasa(sender_id, extracted_text)

    # If the screenshot text is longer than Rasa's hosted 420-char LLM limit and the user
    # didn't ask a separate specific question, analyze the FULL untruncated text directly
    # with SettleNL's glossary/letter analyzer so nothing past 380 chars is missed.
    full_letter_explanation = _local_letter_fallback(extracted_text)
    if (
        len(extracted_text) > MAX_RASA_MESSAGE_CHARS - 25
        and is_generic_screenshot_prompt(user_message)
        and full_letter_explanation
    ):
        return jsonify({
            "messages": [
                {"text": full_letter_explanation, "buttons": MULTIMODAL_LETTER_SUGGESTIONS},
            ],
            "suggestions": MULTIMODAL_LETTER_SUGGESTIONS,
            "context": {"session_id": sender_id},
            "actions": [],
            "sender_id": sender_id,
            "multimodal": multimodal_meta,
        })

    rasa_message = analysis["rasa_message"]
    try:
        rasa_data = _post_to_rasa(sender_id, rasa_message, timeout=35)
        # On a new conversation Rasa starts the session on this first message, which drops
        # the slots synced above; sync again so follow-up turns still see the letter.
        _sync_letter_slot_to_rasa(sender_id, extracted_text)
        result = process_rasa_response(rasa_data, {"session_id": sender_id})

        # If Rasa entered share_letter_content and asked the user to paste the letter,
        # automatically send a concise (<= 380 char) excerpt as the next turn.
        combined_reply = " ".join(m.get("text", "") for m in result.get("messages", [])).lower()
        if any(
            phrase in combined_reply
            for phrase in ("paste the text", "share the text", "send me the text", "copy and paste")
        ):
            condensed = condense_text_for_rasa(extracted_text, max_chars=MAX_RASA_MESSAGE_CHARS)
            follow_up = _post_to_rasa(sender_id, condensed, timeout=35)
            follow_result = process_rasa_response(follow_up, {"session_id": sender_id})
            if follow_result.get("messages"):
                result = follow_result
                combined_reply = " ".join(
                    m.get("text", "") for m in result.get("messages", [])
                ).lower()

        # Safety net: if Rasa rejected message length (420-char tutorial-llm limit) or
        # couldn't recognise terms, fall back to full local analysis or a shorter retry.
        too_long = "too long" in combined_reply or "420 characters" in combined_reply
        if too_long and user_message and not is_generic_screenshot_prompt(user_message):
            shorter = condense_text_for_rasa(extracted_text, max_chars=max(80, 260 - len(user_message)))
            retry_msg = f"{user_message} ({shorter})"[:320]
            retry_data = _post_to_rasa(sender_id, retry_msg, timeout=35)
            retry_result = process_rasa_response(retry_data, {"session_id": sender_id})
            if retry_result.get("messages"):
                result = retry_result
                combined_reply = " ".join(
                    m.get("text", "") for m in result.get("messages", [])
                ).lower()
                too_long = "too long" in combined_reply or "420 characters" in combined_reply

        if (
            too_long
            or not result.get("messages")
            or "could not recognise any official terms" in combined_reply
            or "didn't receive a proper response" in combined_reply
            or "can help with dutch letters" in combined_reply
        ):
            if full_letter_explanation:
                result["messages"] = [{"text": full_letter_explanation, "buttons": MULTIMODAL_LETTER_SUGGESTIONS}]
                result["suggestions"] = MULTIMODAL_LETTER_SUGGESTIONS
            elif too_long:
                result["messages"] = [{
                    "text": (
                        "I read the text from your screenshot, but it had too much text for Rasa's "
                        "420-character limit and no standard Dutch glossary terms were matched. "
                        "Try asking a short specific question about the screenshot, cropping to the "
                        "key paragraph, or adding `GEMINI_API_KEY` / `OPENAI_API_KEY` in `.env` "
                        "for full Vision AI answers."
                    )
                }]

        result["sender_id"] = sender_id
        result["multimodal"] = multimodal_meta
        return jsonify(result)
    except RequestException as e:
        logger.error("Error communicating with Rasa server for screenshot: %s", e)
        fallback_expl = _local_letter_fallback(extracted_text)
        if fallback_expl:
            return jsonify({
                "messages": [{"text": fallback_expl, "buttons": MULTIMODAL_LETTER_SUGGESTIONS}],
                "suggestions": MULTIMODAL_LETTER_SUGGESTIONS,
                "context": {"session_id": sender_id},
                "actions": [],
                "sender_id": sender_id,
                "multimodal": multimodal_meta,
            })
        return jsonify({
            "error": str(e),
            "sender_id": sender_id,
            "context": {"session_id": sender_id},
            "multimodal": multimodal_meta,
            "messages": [{
                "text": "I read the text from your screenshot, but couldn't reach the Rasa server right now. Please try again."
            }],
        }), 500


def _shorten_long_message(message, limit=MAX_RASA_MESSAGE_CHARS):
    """Keep long rambling messages under Rasa's 420-char LLM limit.

    The actual question is usually at the end, so keep the last sentences that fit.
    """
    text = " ".join(message.split())
    if len(text) <= limit:
        return message
    sentences = re.split(r"(?<=[.!?])\s+", text)
    kept = []
    for sentence in reversed(sentences):
        if len(" ".join([sentence] + kept)) > limit:
            break
        kept.insert(0, sentence)
    if not kept:
        return text[-limit:]
    return " ".join(kept)


# Handle Rasa messages
@app.route('/api/send_message', methods=['POST'])
def send_message():
    data = request.get_json(silent=True) or {}
    message = data.get('message')
    context = data.get('context') or {}
    sender_id = _resolve_sender_id(data, context)

    rasa_url = os.environ.get('RASA_URL', DEFAULT_RASA_URL)
    if isinstance(message, str):
        message = _shorten_long_message(message)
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
        if (
            not rasa_data
            and message
            and result.get("messages")
            and "didn't receive a proper response" in result["messages"][0].get("text", "").lower()
        ):
            try:
                from actions.router import answer_free_text
                recovered = answer_free_text(message)
                if recovered:
                    result["messages"] = [{"text": recovered}]
            except Exception as exc:
                logger.debug("Empty-response recovery skipped: %s", exc)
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
        "actions": [],
        "suggestions": [],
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

    for msg in reversed(result["messages"]):
        buttons = msg.get("buttons")
        if buttons:
            result["suggestions"] = [
                {
                    "title": str(b.get("title") or b.get("payload") or "").strip(),
                    "payload": str(b.get("payload") or b.get("title") or "").strip(),
                }
                for b in buttons
                if isinstance(b, dict) and (b.get("title") or b.get("payload"))
            ]
            break

    return result

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 3000))
    logger.info(f"Chatbot server running on http://localhost:{port}")
    logger.info("To use with Rasa, make sure to start the Rasa server with:")
    logger.info("  - rasa run --enable-api --cors \"*\"")
    app.run(debug=True, port=port)
