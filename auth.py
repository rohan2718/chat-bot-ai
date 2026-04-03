"""
auth.py — User authentication with plan, role, and 2FA support.
FIXES:
  - All row.get() calls safe against missing columns
  - is_verified, twofa_secret, twofa_enabled use safe defaults
  - plan / role default correctly
  - get_plan_limits() returns safe fallback dict if DB unavailable
"""
import uuid
import logging
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from db import get_db, db_query, db_execute

logger = logging.getLogger(__name__)


class User(UserMixin):
    def __init__(self, row: dict):
        self.id            = row["id"]
        self.name          = row["name"]
        self.email         = row["email"]
        self.password_hash = row["password_hash"]
        # Safe defaults for columns added via migration
        self.is_verified   = bool(row.get("is_verified", True))
        self.twofa_secret  = row.get("twofa_secret")
        self.twofa_enabled = bool(row.get("twofa_enabled", False))
        self.plan          = row.get("plan", "free") or "free"
        self.role          = row.get("role", "user") or "user"

    @property
    def is_admin(self):
        return self.role == "admin"

    def get_plan_limits(self):
        """Return plan limits dict. Falls back to safe free-tier defaults."""
        try:
            row = db_query(
                "SELECT * FROM plan_limits WHERE plan = %s",
                (self.plan,)
            )
            if row:
                return row
        except Exception as e:
            logger.warning("[get_plan_limits] DB error: %s", e)
        # Safe fallback — free tier
        return {
            "plan":           self.plan,
            "daily_messages": 50,
            "max_datasets":   3,
            "max_rows":       10000,
            "max_file_mb":    10,
            "api_access":     0,
            "team_members":   1,
        }


# ── Factory ────────────────────────────────────────────────────────────────
def _user_from_row(row):
    return User(row) if row else None


# ── CRUD ────────────────────────────────────────────────────────────────────
def create_user(name, email, password):
    user_id       = str(uuid.uuid4())
    password_hash = generate_password_hash(password)
    ok = db_execute(
        """
        INSERT INTO users
            (id, name, email, password_hash, is_verified, twofa_secret, twofa_enabled, plan, role)
        VALUES (%s, %s, %s, %s, 0, NULL, 0, 'free', 'user')
        """,
        (user_id, name, email, password_hash),
    )
    if ok:
        logger.info("[create_user] created %s", email)
    return ok


def authenticate_user(email, password):
    row = db_query("SELECT * FROM users WHERE email = %s", (email,))
    if row and check_password_hash(row["password_hash"], password):
        db_execute(
            "UPDATE users SET last_login = NOW() WHERE id = %s",
            (row["id"],)
        )
        return _user_from_row(row)
    return None


def get_user_by_id(user_id):
    row = db_query("SELECT * FROM users WHERE id = %s", (user_id,))
    return _user_from_row(row)


def get_all_users():
    """Admin: return all users."""
    db     = get_db()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute(
            "SELECT id, name, email, plan, role, created_at, last_login "
            "FROM users ORDER BY created_at DESC"
        )
        return cursor.fetchall()
    except Exception as e:
        logger.error("[get_all_users] %s", e)
        return []
    finally:
        cursor.close()
        db.close()


def update_user_plan(user_id, plan):
    return db_execute("UPDATE users SET plan=%s WHERE id=%s", (plan, user_id))


def delete_user_by_id(user_id):
    return db_execute("DELETE FROM users WHERE id=%s", (user_id,))