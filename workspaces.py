"""
workspaces.py — Workspace and team management service.
FIXES:
  - All DB cursors closed in finally blocks
  - accept_invite datetime comparison is timezone-safe
  - remove_member guards against removing workspace owner
"""
import uuid
import secrets
import logging
from datetime import datetime, timedelta
from db import get_db, db_execute, db_query

logger = logging.getLogger(__name__)


def create_workspace(name: str, owner_id: str):
    ws_id = str(uuid.uuid4())
    ok = db_execute(
        "INSERT INTO workspaces (id, name, owner_id) VALUES (%s, %s, %s)",
        (ws_id, name.strip()[:255], owner_id)
    )
    if ok:
        db_execute(
            "INSERT INTO workspace_members (workspace_id, user_id, role) VALUES (%s, %s, 'owner')",
            (ws_id, owner_id)
        )
    return ws_id if ok else None


def get_user_workspaces(user_id: str) -> list:
    db = get_db()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute(
            """
            SELECT w.id, w.name, w.owner_id, wm.role, w.created_at
            FROM workspaces w
            JOIN workspace_members wm ON wm.workspace_id = w.id
            WHERE wm.user_id = %s
            ORDER BY w.created_at DESC
            """,
            (user_id,)
        )
        return cursor.fetchall()
    except Exception as e:
        logger.error("[get_user_workspaces] %s", e)
        return []
    finally:
        cursor.close()
        db.close()


def get_workspace_members(workspace_id: str) -> list:
    db = get_db()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute(
            """
            SELECT u.id, u.name, u.email, wm.role, wm.joined_at
            FROM workspace_members wm
            JOIN users u ON u.id = wm.user_id
            WHERE wm.workspace_id = %s
            ORDER BY wm.joined_at ASC
            """,
            (workspace_id,)
        )
        return cursor.fetchall()
    except Exception as e:
        logger.error("[get_workspace_members] %s", e)
        return []
    finally:
        cursor.close()
        db.close()


def user_can_access_workspace(user_id: str, workspace_id: str) -> bool:
    row = db_query(
        "SELECT 1 FROM workspace_members WHERE workspace_id = %s AND user_id = %s",
        (workspace_id, user_id)
    )
    return bool(row)


def create_invite(workspace_id: str, email: str, role: str = "viewer"):
    token   = secrets.token_hex(32)
    expires = datetime.now() + timedelta(days=7)
    ok = db_execute(
        """
        INSERT INTO workspace_invites (id, workspace_id, email, role, token, expires_at)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (str(uuid.uuid4()), workspace_id, email, role, token, expires)
    )
    return token if ok else None


def accept_invite(token: str, user_id: str) -> tuple:
    row = db_query(
        "SELECT * FROM workspace_invites WHERE token = %s AND accepted = 0",
        (token,)
    )
    if not row:
        return False, "Invalid or expired invite."

    # Safely compare datetimes (both naive)
    expires_at = row["expires_at"]
    if isinstance(expires_at, str):
        try:
            expires_at = datetime.fromisoformat(expires_at)
        except Exception:
            return False, "Could not parse invite expiry."

    if datetime.now() > expires_at:
        return False, "Invite has expired."

    db_execute(
        "INSERT IGNORE INTO workspace_members (workspace_id, user_id, role) VALUES (%s, %s, %s)",
        (row["workspace_id"], user_id, row["role"])
    )
    db_execute(
        "UPDATE workspace_invites SET accepted = 1 WHERE token = %s",
        (token,)
    )
    return True, "Joined workspace successfully."


def remove_member(workspace_id: str, user_id: str, requester_id: str) -> bool:
    ws = db_query("SELECT owner_id FROM workspaces WHERE id = %s", (workspace_id,))
    if not ws:
        return False
    if ws["owner_id"] == user_id:
        return False   # Cannot remove the owner
    return db_execute(
        "DELETE FROM workspace_members WHERE workspace_id = %s AND user_id = %s",
        (workspace_id, user_id)
    )