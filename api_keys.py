"""
api_keys.py — Generate and validate API keys for programmatic access.
FIXES:
  - DB cursors always closed in finally blocks
  - validate_api_key handles malformed prefix gracefully
"""
import uuid
import secrets
import hashlib
import logging
from db import get_db, db_execute, db_query

logger = logging.getLogger(__name__)


def _hash_key(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def generate_api_key(user_id: str, name: str = "Default") -> str:
    """Create a new API key, store its hash. Returns the raw key (shown once)."""
    raw    = "nx_" + secrets.token_hex(24)
    prefix = raw[:12]
    ok = db_execute(
        """
        INSERT INTO api_keys (id, user_id, name, key_hash, prefix)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (str(uuid.uuid4()), user_id, name, _hash_key(raw), prefix)
    )
    return raw if ok else None


def get_user_api_keys(user_id: str) -> list:
    db = get_db()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute(
            "SELECT id, name, prefix, last_used, created_at "
            "FROM api_keys WHERE user_id = %s ORDER BY created_at DESC",
            (user_id,)
        )
        return cursor.fetchall()
    except Exception as e:
        logger.error("[get_user_api_keys] %s", e)
        return []
    finally:
        cursor.close()
        db.close()


def validate_api_key(raw: str):
    """Returns User object if valid, else None."""
    from auth import get_user_by_id
    if not raw or not raw.startswith("nx_") or len(raw) < 12:
        return None
    prefix = raw[:12]
    row = db_query(
        "SELECT * FROM api_keys WHERE prefix = %s",
        (prefix,)
    )
    if not row:
        return None
    if row["key_hash"] != _hash_key(raw):
        return None
    # Update last_used timestamp
    db_execute(
        "UPDATE api_keys SET last_used = NOW() WHERE id = %s",
        (row["id"],)
    )
    return get_user_by_id(row["user_id"])


def delete_api_key(user_id: str, key_id: str) -> bool:
    return db_execute(
        "DELETE FROM api_keys WHERE id = %s AND user_id = %s",
        (key_id, user_id)
    )