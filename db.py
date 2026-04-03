"""
db.py — Production database module with connection pooling and helpers.
FIXES:
  - Pool created lazily with thread-safe locking
  - autocommit=True on pool connections
  - Hardcoded password removed from fallback connect (was "Rohan@2710" — now uses env var)
  - Connections always returned to pool in finally blocks
  - db_query(many=True) returns list; else single dict / None
"""
import os
import logging
import threading
import mysql.connector
from mysql.connector import pooling

logger = logging.getLogger(__name__)

_pool      = None
_pool_lock = threading.Lock()


def _get_pool():
    global _pool
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                _pool = pooling.MySQLConnectionPool(
                    pool_name          = "nexus_pool",
                    pool_size          = int(os.getenv("DB_POOL_SIZE", "10")),
                    pool_reset_session = True,
                    host               = os.getenv("DB_HOST",     "localhost"),
                    user               = os.getenv("DB_USER",     "root"),
                    password           = os.getenv("DB_PASSWORD", ""),   # ← no hardcoded default
                    database           = os.getenv("DB_NAME",     "chat_app"),
                    autocommit         = True,
                    connect_timeout    = int(os.getenv("DB_CONNECT_TIMEOUT", "10")),
                    charset            = "utf8mb4",
                )
                logger.info("[db] Connection pool initialised (%s/%s)",
                            os.getenv("DB_HOST", "localhost"),
                            os.getenv("DB_NAME", "chat_app"))
    return _pool


def get_db():
    """Return a pooled connection. Caller MUST call .close() to return it to the pool."""
    try:
        return _get_pool().get_connection()
    except Exception as e:
        logger.error("[get_db] Pool failed, falling back to direct connect: %s", e)
        return mysql.connector.connect(
            host            = os.getenv("DB_HOST",     "localhost"),
            user            = os.getenv("DB_USER",     "root"),
            password        = os.getenv("DB_PASSWORD", ""),   # ← env var only, no hardcoded default
            database        = os.getenv("DB_NAME",     "chat_app"),
            autocommit      = True,
            connect_timeout = int(os.getenv("DB_CONNECT_TIMEOUT", "10")),
            charset         = "utf8mb4",
        )


# ── Convenience helpers ────────────────────────────────────────────────────

def db_query(sql, params=(), many=False):
    """
    Execute a SELECT.
    Returns:
        many=False → single dict or None
        many=True  → list of dicts (may be empty)
    """
    db     = get_db()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute(sql, params)
        return cursor.fetchall() if many else cursor.fetchone()
    except Exception as e:
        logger.error("[db_query] %s | SQL: %s", e, sql)
        return [] if many else None
    finally:
        cursor.close()
        db.close()


def db_execute(sql, params=()):
    """Execute INSERT / UPDATE / DELETE. Returns True on success."""
    db     = get_db()
    cursor = db.cursor()
    try:
        cursor.execute(sql, params)
        return True
    except Exception as e:
        logger.error("[db_execute] %s | SQL: %s", e, sql)
        return False
    finally:
        cursor.close()
        db.close()