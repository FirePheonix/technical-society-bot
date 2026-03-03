import sqlite3
import logging
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

DB_PATH = "bot.db"


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db() -> None:
    """Create all tables if they do not exist. Idempotent."""
    conn = get_connection()
    try:
        cur = conn.cursor()

        cur.execute("""
            CREATE TABLE IF NOT EXISTS users (
                phone_number        TEXT PRIMARY KEY,
                leetcode_username   TEXT,
                codeforces_username TEXT,
                lc_solved           INTEGER DEFAULT 0,
                lc_contests         INTEGER DEFAULT 0,
                cf_contests         INTEGER DEFAULT 0,
                is_eligible         INTEGER DEFAULT 0,
                approved_at         TEXT,
                created_at          TEXT NOT NULL
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS conversation_state (
                phone_number      TEXT PRIMARY KEY,
                step              TEXT NOT NULL DEFAULT 'idle',
                leetcode_username TEXT,
                updated_at        TEXT NOT NULL
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS group_activity (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                group_id      TEXT NOT NULL,
                sender_number TEXT NOT NULL,
                message_text  TEXT,
                timestamp     TEXT NOT NULL
            )
        """)

        cur.execute("""
            CREATE INDEX IF NOT EXISTS idx_ga_group_sender
            ON group_activity(group_id, sender_number, timestamp)
        """)

        conn.commit()
        logger.info("Database initialised successfully")
    except Exception:
        logger.exception("Failed to initialise database")
        raise
    finally:
        conn.close()



def get_conversation_state(phone: str) -> dict | None:
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT * FROM conversation_state WHERE phone_number = ?", (phone,)
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def upsert_conversation_state(phone: str, step: str, lc_username: str = None) -> None:
    now = datetime.now(timezone.utc).isoformat()
    conn = get_connection()
    try:
        conn.execute("""
            INSERT INTO conversation_state (phone_number, step, leetcode_username, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(phone_number) DO UPDATE SET
                step              = excluded.step,
                leetcode_username = COALESCE(excluded.leetcode_username, leetcode_username),
                updated_at        = excluded.updated_at
        """, (phone, step, lc_username, now))
        conn.commit()
    finally:
        conn.close()



def upsert_user(
    phone: str,
    lc_username: str,
    cf_username: str,
    lc_solved: int,
    lc_contests: int,
    cf_contests: int,
    is_eligible: bool,
) -> None:
    now = datetime.now(timezone.utc).isoformat()
    approved_at = now if is_eligible else None
    conn = get_connection()
    try:
        conn.execute("""
            INSERT INTO users
                (phone_number, leetcode_username, codeforces_username,
                 lc_solved, lc_contests, cf_contests,
                 is_eligible, approved_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(phone_number) DO UPDATE SET
                leetcode_username   = excluded.leetcode_username,
                codeforces_username = excluded.codeforces_username,
                lc_solved           = excluded.lc_solved,
                lc_contests         = excluded.lc_contests,
                cf_contests         = excluded.cf_contests,
                is_eligible         = excluded.is_eligible,
                approved_at         = excluded.approved_at
        """, (
            phone, lc_username, cf_username,
            lc_solved, lc_contests, cf_contests,
            1 if is_eligible else 0,
            approved_at, now,
        ))
        conn.commit()
    finally:
        conn.close()


def get_user(phone: str) -> dict | None:
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT * FROM users WHERE phone_number = ?", (phone,)
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()



def insert_group_message(group_id: str, sender: str, text: str) -> None:
    now = datetime.now(timezone.utc).isoformat()
    conn = get_connection()
    try:
        conn.execute("""
            INSERT INTO group_activity (group_id, sender_number, message_text, timestamp)
            VALUES (?, ?, ?, ?)
        """, (group_id, sender, text, now))
        conn.commit()
    finally:
        conn.close()


def get_last_message_per_sender(group_id: str) -> list[dict]:
    """Return one row per sender with their most recent message timestamp."""
    conn = get_connection()
    try:
        rows = conn.execute("""
            SELECT sender_number, MAX(timestamp) AS last_seen
            FROM group_activity
            WHERE group_id = ?
            GROUP BY sender_number
        """, (group_id,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()
