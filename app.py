import json
import logging
import os

import requests
from dotenv import load_dotenv
from flask import Flask, request, jsonify

from database import (
    init_db,
    get_conversation_state,
    upsert_conversation_state,
    upsert_user,
)
from eligibility import fetch_all_stats, check_eligibility, build_result_message
from activity import (
    record_group_message,
    parse_inactivity_command,
    compute_inactive_users,
    format_inactivity_report,
)

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
logger = logging.getLogger(__name__)

# Initialise DB at import time so gunicorn workers all get the tables
init_db()

app = Flask(__name__)

WHATSAPP_TOKEN  = os.environ["WHATSAPP_TOKEN"]
PHONE_NUMBER_ID = os.environ["PHONE_NUMBER_ID"]
VERIFY_TOKEN    = os.environ["VERIFY_TOKEN"]

_admin_raw    = os.getenv("ADMIN_NUMBERS", "")
ADMIN_NUMBERS = {n.strip() for n in _admin_raw.split(",") if n.strip()}

WA_API_URL = f"https://graph.facebook.com/v18.0/{PHONE_NUMBER_ID}/messages"
WA_HEADERS = {
    "Authorization": f"Bearer {WHATSAPP_TOKEN}",
    "Content-Type": "application/json",
}


def send_message(to: str, body: str) -> None:
    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": to,
        "type": "text",
        "text": {"preview_url": False, "body": body},
    }
    try:
        resp = requests.post(WA_API_URL, headers=WA_HEADERS, json=payload, timeout=10)
        resp.raise_for_status()
        logger.info("DM sent to %s", to)
    except requests.RequestException:
        logger.exception("Failed to send DM to %s", to)


def send_group_message(group_id: str, body: str) -> None:
    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "group",
        "to": group_id,
        "type": "text",
        "text": {"preview_url": False, "body": body},
    }
    try:
        resp = requests.post(WA_API_URL, headers=WA_HEADERS, json=payload, timeout=10)
        resp.raise_for_status()
        logger.info("Group message sent to %s", group_id)
    except requests.RequestException:
        logger.exception("Failed to send group message to %s", group_id)


def extract_message_data(payload: dict) -> dict | None:
    """Parse webhook payload into a normalised dict. Returns None if not a message."""
    try:
        value = payload["entry"][0]["changes"][0]["value"]
    except (KeyError, IndexError):
        return None

    if "messages" not in value:
        return None

    raw_msg  = value["messages"][0]
    sender   = raw_msg.get("from", "")
    msg_type = raw_msg.get("type", "")
    text     = raw_msg.get("text", {}).get("body") if msg_type == "text" else None

    # Group detection: explicit field → context field → @g.us JID
    group_id = raw_msg.get("group_id") or raw_msg.get("context", {}).get("group_id")
    if group_id is None:
        to_field = raw_msg.get("to", "")
        if "@g.us" in to_field:
            group_id = to_field
        elif "conversation" in raw_msg:
            conv_id = raw_msg["conversation"].get("id", "")
            if "@g.us" in conv_id:
                group_id = conv_id

    return {"from": sender, "text": text, "type": msg_type, "group_id": group_id, "value": value}


def handle_dm(phone: str, text: str | None) -> None:
    """Drive the multi-step eligibility conversation."""
    text  = (text or "").strip()
    state = get_conversation_state(phone)
    step  = state["step"] if state else "idle"

    logger.info("DM from %s | step=%s | text=%r", phone, step, text[:60] if text else "")

    if step in ("idle", "done") or step is None:
        upsert_conversation_state(phone, "ask_lc")
        send_message(
            phone,
            "Welcome! To check your competitive programming eligibility, "
            "please enter your *LeetCode username*.",
        )
        return

    if step == "ask_lc":
        if not text:
            send_message(phone, "Please enter your LeetCode username.")
            return
        upsert_conversation_state(phone, "ask_cf", lc_username=text)
        send_message(
            phone,
            f"Got it! LeetCode: *{text}*\n\nNow please enter your *Codeforces handle*.",
        )
        return

    if step == "ask_cf":
        if not text:
            send_message(phone, "Please enter your Codeforces handle.")
            return

        cf_handle   = text
        lc_username = (state or {}).get("leetcode_username", "")

        send_message(phone, "Fetching your stats, please wait a moment...")

        stats    = fetch_all_stats(lc_username, cf_handle)
        eligible = check_eligibility(stats) if stats.fetch_succeeded else False

        try:
            upsert_user(
                phone=phone,
                lc_username=lc_username,
                cf_username=cf_handle,
                lc_solved=stats.lc_solved,
                lc_contests=stats.lc_contests,
                cf_contests=stats.cf_contests,
                is_eligible=eligible,
            )
        except Exception:
            logger.exception("Failed to save user record for %s", phone)

        upsert_conversation_state(phone, "done")
        send_message(phone, build_result_message(lc_username, cf_handle, stats))
        send_message(phone, "Send any message to check again with different usernames.")
        return

    logger.warning("Unknown step '%s' for %s, resetting", step, phone)
    upsert_conversation_state(phone, "idle")
    send_message(phone, "Something went wrong. Please send any message to start over.")


def handle_group_message(group_id: str, sender: str, text: str | None) -> None:
    """Record the group message and handle admin inactivity command."""
    record_group_message(group_id, sender, text or "")

    if not text:
        return

    threshold_days = parse_inactivity_command(text)
    if threshold_days is None:
        return

    if sender not in ADMIN_NUMBERS:
        logger.info("Inactivity command from non-admin %s in group %s — ignored", sender, group_id)
        return

    logger.info("Admin %s triggered inactivity check in group %s for %d days", sender, group_id, threshold_days)
    inactive = compute_inactive_users(group_id, threshold_days)
    send_group_message(group_id, format_inactivity_report(threshold_days, inactive))


@app.get("/webhook")
def verify_webhook():
    mode      = request.args.get("hub.mode")
    token     = request.args.get("hub.verify_token")
    challenge = request.args.get("hub.challenge")

    if mode == "subscribe" and token == VERIFY_TOKEN:
        logger.info("Webhook verified successfully")
        return challenge, 200

    logger.warning("Webhook verification failed: mode=%s token_match=%s", mode, token == VERIFY_TOKEN)
    return "Forbidden", 403


@app.post("/webhook")
def webhook():
    raw = request.get_json(silent=True)

    if raw is None:
        logger.warning("Received non-JSON POST to /webhook")
        return jsonify({"status": "ignored"}), 200

    logger.debug("Webhook payload: %s", json.dumps(raw))

    if raw.get("object") != "whatsapp_business_account":
        return jsonify({"status": "not_whatsapp"}), 200

    try:
        change = raw["entry"][0]["changes"][0]
    except (KeyError, IndexError):
        return jsonify({"status": "malformed"}), 200

    if change.get("field") != "messages":
        return jsonify({"status": "ack"}), 200

    value = change.get("value", {})
    if "messages" not in value:
        return jsonify({"status": "status_update"}), 200

    msg_data = extract_message_data(raw)
    if msg_data is None:
        return jsonify({"status": "parse_failed"}), 200

    sender   = msg_data["from"]
    text     = msg_data["text"]
    group_id = msg_data["group_id"]

    bot_phone = value.get("metadata", {}).get("display_phone_number", "")
    if sender == bot_phone:
        return jsonify({"status": "self_message"}), 200

    if group_id:
        handle_group_message(group_id, sender, text)
    else:
        if msg_data["type"] == "text":
            handle_dm(sender, text)
        else:
            send_message(sender, "I can only process text messages. Please type your response.")

    return jsonify({"status": "ok"}), 200


@app.get("/health")
def health():
    return jsonify({"status": "ok"}), 200


if __name__ == "__main__":
    port = int(os.getenv("PORT", 5000))
    logger.info("Starting WhatsApp bot on port %d", port)
    app.run(host="0.0.0.0", port=port, debug=False)
