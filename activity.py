import logging
import re
from datetime import datetime, timezone, timedelta

from database import insert_group_message, get_last_message_per_sender

logger = logging.getLogger(__name__)

# Pattern: "@bot check inactivity X" where X is a positive integer
INACTIVITY_CMD_RE = re.compile(
    r"@bot\s+check\s+inactivity\s+(\d+)",
    re.IGNORECASE,
)


def record_group_message(group_id: str, sender: str, text: str) -> None:
    """Persist a group message to the activity log."""
    try:
        insert_group_message(group_id, sender, text or "")
        logger.debug("Recorded group msg: group=%s sender=%s", group_id, sender)
    except Exception:
        logger.exception("Failed to record group message")


def parse_inactivity_command(text: str) -> int | None:
    """
    If text matches the inactivity check command, return the day threshold.
    Otherwise return None.
    """
    if not text:
        return None
    match = INACTIVITY_CMD_RE.search(text)
    return int(match.group(1)) if match else None


def compute_inactive_users(group_id: str, days: int) -> list[dict]:
    """
    Return a list of dicts with keys 'sender_number' and 'days_inactive'
    for all senders whose last message was more than `days` ago.
    Sorted by days_inactive descending.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    rows = get_last_message_per_sender(group_id)
    inactive = []

    for row in rows:
        try:
            last_seen_str = row["last_seen"]
            last_seen = datetime.fromisoformat(last_seen_str)
            # Normalise naive timestamps (legacy rows) to UTC
            if last_seen.tzinfo is None:
                last_seen = last_seen.replace(tzinfo=timezone.utc)

            if last_seen < cutoff:
                delta_days = (datetime.now(timezone.utc) - last_seen).days
                inactive.append({
                    "sender_number": row["sender_number"],
                    "days_inactive": delta_days,
                })
        except Exception:
            logger.warning(
                "Could not parse timestamp for sender %s",
                row.get("sender_number"),
            )

    inactive.sort(key=lambda x: x["days_inactive"], reverse=True)
    return inactive


def format_inactivity_report(days: int, inactive_users: list[dict]) -> str:
    if not inactive_users:
        return f"No inactive users found for the last {days} days."

    lines = [f"Inactive users ({days} days):"]
    for user in inactive_users:
        num = user["sender_number"]
        d = user["days_inactive"]
        lines.append(f"@{num} (last active: {d} days ago)")

    return "\n".join(lines)
