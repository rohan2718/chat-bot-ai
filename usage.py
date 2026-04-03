"""
usage.py — Usage tracking, quota enforcement, and daily limit checks.
FIXES:
  - log_event safely skips None/non-string user_id values
  - get_today_count / get_total_count always close connections
  - get_admin_stats safely handles empty result sets
"""
import logging
from db import get_db, db_execute

logger = logging.getLogger(__name__)

# user_id values that are NOT real users and should not be counted
_SYSTEM_USER_IDS = {"system", "anonymous", ""}


def log_event(user_id: str, event_type: str, meta: str = None):
    """Record a usage event (non-blocking).
    Skips invalid / system user_id values to avoid DB constraint violations.
    """
    if not user_id or not isinstance(user_id, str) or user_id in _SYSTEM_USER_IDS:
        logger.debug("[log_event] skipping event '%s' — no valid user_id", event_type)
        return
    try:
        db_execute(
            "INSERT INTO usage_log (user_id, event_type, meta) VALUES (%s, %s, %s)",
            (user_id, event_type, meta)
        )
    except Exception as e:
        logger.warning("[log_event] %s", e)


def get_today_count(user_id: str, event_type: str) -> int:
    """Count events of a type for today."""
    db     = get_db()
    cursor = db.cursor()
    try:
        cursor.execute(
            """
            SELECT COUNT(*) FROM usage_log
            WHERE user_id = %s AND event_type = %s
              AND DATE(created_at) = CURDATE()
            """,
            (user_id, event_type)
        )
        row = cursor.fetchone()
        return row[0] if row else 0
    except Exception as e:
        logger.error("[get_today_count] %s", e)
        return 0
    finally:
        cursor.close()
        db.close()


def get_total_count(user_id: str, event_type: str) -> int:
    db     = get_db()
    cursor = db.cursor()
    try:
        cursor.execute(
            "SELECT COUNT(*) FROM usage_log WHERE user_id = %s AND event_type = %s",
            (user_id, event_type)
        )
        row = cursor.fetchone()
        return row[0] if row else 0
    except Exception as e:
        logger.error("[get_total_count] %s", e)
        return 0
    finally:
        cursor.close()
        db.close()


def check_message_quota(user, limits: dict) -> tuple:
    """Returns (allowed: bool, reason: str)."""
    used  = get_today_count(user.id, "message")
    limit = limits.get("daily_messages", 50)
    if used >= limit:
        return False, f"Daily message limit reached ({limit}/day). Upgrade your plan to continue."
    return True, ""


def check_dataset_quota(user, limits: dict) -> tuple:
    from datasets import get_user_datasets
    datasets = get_user_datasets(user.id)
    limit    = limits.get("max_datasets", 3)
    if len(datasets) >= limit:
        return False, f"Dataset limit reached ({limit} datasets). Delete a dataset or upgrade."
    return True, ""


def get_usage_summary(user_id: str, limits: dict) -> dict:
    """Full usage snapshot for the UI quota bar."""
    msg_today = get_today_count(user_id, "message")
    uploads   = get_total_count(user_id, "upload")
    exports   = get_total_count(user_id, "export")
    daily_max = max(limits.get("daily_messages", 50), 1)

    return {
        "messages_today": msg_today,
        "messages_limit": daily_max,
        "uploads_total":  uploads,
        "exports_total":  exports,
        "msg_pct":        min(100, int(msg_today / daily_max * 100)),
    }


def get_admin_stats() -> dict:
    """System-wide stats for admin dashboard."""
    db     = get_db()
    cursor = db.cursor(dictionary=True)
    try:
        stats = {}

        cursor.execute("SELECT COUNT(*) AS cnt FROM users")
        row = cursor.fetchone()
        stats["total_users"] = row["cnt"] if row else 0

        cursor.execute("SELECT COUNT(*) AS cnt FROM datasets")
        row = cursor.fetchone()
        stats["total_datasets"] = row["cnt"] if row else 0

        cursor.execute(
            "SELECT COUNT(*) AS cnt FROM usage_log WHERE DATE(created_at) = CURDATE()"
        )
        row = cursor.fetchone()
        stats["events_today"] = row["cnt"] if row else 0

        cursor.execute(
            "SELECT COUNT(*) AS cnt FROM usage_log "
            "WHERE event_type='message' AND DATE(created_at)=CURDATE()"
        )
        row = cursor.fetchone()
        stats["messages_today"] = row["cnt"] if row else 0

        cursor.execute(
            """
            SELECT u.email, u.plan, u.name,
                   COUNT(ul.id) AS events_today
            FROM users u
            LEFT JOIN usage_log ul ON ul.user_id = u.id AND DATE(ul.created_at) = CURDATE()
            GROUP BY u.id, u.email, u.plan, u.name
            ORDER BY events_today DESC
            LIMIT 10
            """
        )
        stats["top_users"] = cursor.fetchall()

        cursor.execute(
            "SELECT plan, COUNT(*) AS cnt FROM users GROUP BY plan"
        )
        stats["plan_breakdown"] = cursor.fetchall()

        return stats
    except Exception as e:
        logger.error("[get_admin_stats] %s", e)
        return {}
    finally:
        cursor.close()
        db.close()