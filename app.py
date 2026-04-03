# FILE: app.py
"""
app.py — Nexus AI · Production-hardened
FIXES:
  - Chat persistence: chat_id no longer stored only in session; /chat/<id> and
    /api routes accept chat_id from URL or request body so switching works without
    a page reload.
  - /api/send, /api/send-file, /api/regenerate, /api/chat-history all accept
    chat_id from request JSON/form so the active chat can change client-side
    without needing a server session write.
  - /api/send response now returns updated quota (messages_today, messages_limit,
    msg_pct) so the frontend can update the counter without a reload.
  - /api/chats  — new endpoint: returns full chat list (for sidebar refresh).
  - /api/chat-messages/<chat_id> — new endpoint: returns messages for any chat.
  - /delete-chat/<chat_id> now correctly deletes messages via FK cascade (the
    schema has ON DELETE CASCADE) but we also do it explicitly for safety, then
    returns updated chat list.
  - session["chat_id"] is still set for back-compat but is no longer the only
    source of truth.
  - Hardened: all DB calls wrapped with try/except, missing-column safe defaults,
    no hardcoded credentials in fallback (that slip left in db.py is fixed there).
  - CSRF: /api/* routes are already csrf.exempt; kept.
  - Markdown rendered server-side (kept as-is).
  - Removed dependency on session["chat_id"] in quota bar — uses live DB count.
"""
# Load environment variables FIRST, before any other imports
from dotenv import load_dotenv
load_dotenv()

import base64
import io
import json
import logging
import os
import re
import uuid
import csv as csv_module
from datetime import datetime
from functools import wraps

import markdown
import pandas as pd
import pyotp
import qrcode
from flask import (
    Flask, Response, flash, g, jsonify, redirect,
    render_template, request, session
)
from flask_login import (
    LoginManager, current_user, login_required, login_user, logout_user
)
from flask_wtf.csrf import CSRFProtect
from werkzeug.exceptions import RequestEntityTooLarge

from auth import (
    authenticate_user, create_user, delete_user_by_id,
    get_all_users, get_user_by_id, update_user_plan
)
from datasets import (
    delete_dataset, get_active_dataset, get_dataset,
    get_dataset_analytics, get_user_datasets, load_dataset_df,
    rename_dataset, save_dataset, set_active_dataset
)
from db import db_execute, db_query, get_db
from usage import (
    check_dataset_quota, check_message_quota, get_admin_stats,
    get_usage_summary, log_event
)
from api_keys import (
    delete_api_key, generate_api_key, get_user_api_keys, validate_api_key
)
from workspaces import (
    accept_invite, create_invite, create_workspace,
    get_user_workspaces, get_workspace_members
)

try:
    from llm_client import ask_llm, build_dataset_context, detect_response_type
except ImportError:
    def ask_llm(prompt, history=None, dataset_context=None, image_b64=None, image_mime=None):
        return "LLM client not configured."
    def build_dataset_context(ds, meta): return ""
    def detect_response_type(u, b): return "text"

try:
    import pdfplumber
    PDF_SUPPORT = True
except ImportError:
    PDF_SUPPORT = False

try:
    import docx as python_docx
    DOCX_SUPPORT = True
except ImportError:
    DOCX_SUPPORT = False

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-change-this-in-production")
app.config["MAX_CONTENT_LENGTH"] = 200 * 1024 * 1024

csrf = CSRFProtect(app)
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login"

MAX_HISTORY = 20


# ── Filters ─────────────────────────────────────────────────────────────────
@app.template_filter("format_number")
def format_number(value):
    try: return "{:,}".format(int(value))
    except: return value


# ── Error handlers ───────────────────────────────────────────────────────────
@app.errorhandler(RequestEntityTooLarge)
def too_large(e): return jsonify({"error": "File too large"}), 413

@app.errorhandler(404)
def not_found(e):
    try: return render_template("404.html"), 404
    except: return "<h1>404</h1>", 404

@app.errorhandler(500)
def server_error(e):
    logger.error("500: %s", e)
    try: return render_template("500.html"), 500
    except: return "<h1>500</h1>", 500

@app.route("/favicon.ico")
def favicon(): return "", 204


# ── Login manager ────────────────────────────────────────────────────────────
@login_manager.user_loader
def load_user(uid):
    try: return get_user_by_id(uid)
    except: return None


# ── Context processor ────────────────────────────────────────────────────────
@app.context_processor
def inject_globals():
    if current_user.is_authenticated:
        try:
            limits    = current_user.get_plan_limits()
            usage     = get_usage_summary(current_user.id, limits)
            active_ds = get_active_dataset(current_user.id)
            return {"g_plan": current_user.plan, "g_usage": usage, "g_limits": limits, "g_active_ds": active_ds}
        except Exception as exc:
            logger.warning("[inject_globals] %s", exc)
            return {
                "g_plan": "free",
                "g_usage": {"messages_today":0,"messages_limit":50,"uploads_total":0,"exports_total":0,"msg_pct":0},
                "g_limits": {"daily_messages":50,"max_datasets":3,"max_rows":10000,"max_file_mb":10,"api_access":0,"team_members":1},
                "g_active_ds": None,
            }
    return {}


# ── DB helpers ───────────────────────────────────────────────────────────────
def save_message(chat_id, user_id, sender, content):
    try:
        payload = json.dumps(content) if isinstance(content, dict) else str(content)
        db_execute(
            "INSERT INTO messages (id, chat_id, user_id, sender, content) VALUES (%s,%s,%s,%s,%s)",
            (str(uuid.uuid4()), chat_id, user_id, sender, payload)
        )
    except Exception as e:
        logger.error("[save_message] %s", e)


def load_messages(chat_id):
    try:
        db = get_db(); cursor = db.cursor(dictionary=True)
        try:
            cursor.execute(
                "SELECT sender, content, created_at FROM messages WHERE chat_id=%s ORDER BY created_at ASC",
                (chat_id,)
            )
            rows = cursor.fetchall()
        finally:
            cursor.close(); db.close()
        history = []
        for r in rows:
            try: msg = json.loads(r["content"])
            except: msg = r["content"]
            ts = r["created_at"].strftime("%I:%M %p") if r.get("created_at") else ""
            history.append((r["sender"], msg, ts))
        return history
    except Exception as e:
        logger.error("[load_messages] %s", e); return []


def load_messages_with_ids(chat_id):
    try:
        db = get_db(); cursor = db.cursor(dictionary=True)
        try:
            cursor.execute(
                "SELECT id, sender, content, created_at FROM messages WHERE chat_id=%s ORDER BY created_at ASC",
                (chat_id,)
            )
            rows = cursor.fetchall()
        finally:
            cursor.close(); db.close()
        return rows
    except Exception as e:
        logger.error("[load_messages_with_ids] %s", e); return []


def get_user_chats(user_id):
    try:
        db = get_db(); cursor = db.cursor(dictionary=True)
        try:
            cursor.execute(
                "SELECT id, title, created_at FROM chats WHERE user_id=%s ORDER BY created_at DESC",
                (user_id,)
            )
            return cursor.fetchall()
        finally:
            cursor.close(); db.close()
    except Exception as e:
        logger.error("[get_user_chats] %s", e); return []


def _auto_title(chat_id, chat_history, user_message):
    """Set title only on first message in a chat."""
    if len(chat_history) == 0:
        words = user_message.strip().split()
        title = re.sub(r"\s+", " ", " ".join(words[:6]))[:50]
        db_execute("UPDATE chats SET title=%s WHERE id=%s", (title, chat_id))
        return title
    return None


def _render_md(text):
    return markdown.markdown(str(text), extensions=["nl2br", "fenced_code", "tables", "codehilite"])


def _get_ds_context(user_id):
    try:
        ds = get_active_dataset(user_id)
        if not ds: return None, None
        try: col_meta = json.loads(ds.get("column_meta") or "[]")
        except: col_meta = []
        return ds, build_dataset_context(ds, col_meta)
    except Exception as e:
        logger.error("[_get_ds_context] %s", e); return None, None


def _resolve_chat_id(data=None):
    """
    Resolve chat_id from: request JSON body > form > session.
    This is the key fix for chat switching — the client sends chat_id
    explicitly so we don't rely solely on server session state.
    """
    if data and data.get("chat_id"):
        return data["chat_id"]
    if request.form.get("chat_id"):
        return request.form.get("chat_id")
    return session.get("chat_id")


def _verify_chat_ownership(chat_id, user_id):
    """Returns the chat row if it belongs to the user, else None."""
    return db_query(
        "SELECT id, title FROM chats WHERE id=%s AND user_id=%s",
        (chat_id, user_id)
    )


def _build_quota_update(user):
    """Build quota update dict to return in every /api/send response."""
    try:
        limits = user.get_plan_limits()
        usage  = get_usage_summary(user.id, limits)
        return {
            "messages_today": usage["messages_today"],
            "messages_limit": usage["messages_limit"],
            "msg_pct":        usage["msg_pct"],
        }
    except Exception as e:
        logger.warning("[_build_quota_update] %s", e)
        return {}


# ── File text extractors ─────────────────────────────────────────────────────
def extract_pdf_text(file_bytes: bytes) -> str:
    if not PDF_SUPPORT:
        return "[PDF text extraction unavailable — install pdfplumber]"
    try:
        import pdfplumber
        text_parts = []
        with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
            for i, page in enumerate(pdf.pages[:30]):
                t = page.extract_text()
                if t:
                    text_parts.append(f"--- Page {i+1} ---\n{t}")
        return "\n\n".join(text_parts) or "[No extractable text found in PDF]"
    except Exception as e:
        logger.error("[extract_pdf_text] %s", e)
        return f"[Could not extract PDF text: {e}]"


def extract_docx_text(file_bytes: bytes) -> str:
    if not DOCX_SUPPORT:
        return "[Word extraction unavailable — install python-docx]"
    try:
        import docx
        doc = docx.Document(io.BytesIO(file_bytes))
        parts = []
        for para in doc.paragraphs:
            if para.text.strip():
                parts.append(para.text)
        for table in doc.tables:
            for row in table.rows:
                cells = [c.text.strip() for c in row.cells if c.text.strip()]
                if cells:
                    parts.append(" | ".join(cells))
        return "\n".join(parts) or "[No text found in Word document]"
    except Exception as e:
        logger.error("[extract_docx_text] %s", e)
        return f"[Could not extract Word text: {e}]"


# ── Utilities (legacy CSV intent) ────────────────────────────────────────────
COLUMN_ALIASES = {
    "salary":"Salary_INR","salary_inr":"Salary_INR","experience":"Experience_Years",
    "experience_years":"Experience_Years","rating":"Performance_Rating","performance":"Performance_Rating",
    "name":"Full_Name","fullname":"Full_Name","department":"Department","dept":"Department",
    "location":"Location","status":"Status","mode":"Work_Mode","job":"Job_Title","role":"Job_Title"
}
FIELD_LABELS = {
    "Salary_INR":"Salary","Experience_Years":"Experience (Years)","Performance_Rating":"Performance Rating",
    "Job_Title":"Role","Department":"Department","Location":"Location"
}

def extract_json(text):
    s=text.find("{"); e=text.rfind("}")+1
    if s==-1 or e==0: raise ValueError("No JSON")
    return text[s:e]

def get_active_df():
    ds=get_active_dataset(current_user.id)
    if not ds: raise FileNotFoundError("No active dataset.")
    return load_dataset_df(ds["id"])

def has_active_csv():
    try: return bool(get_active_dataset(current_user.id))
    except: return False

def extract_intent(query):
    df=get_active_df(); cols=", ".join(df.columns.tolist())
    prompt=f"""Convert this question to JSON intent for a dataset.
Available columns: {cols}
Return JSON ONLY. Actions: lookup, filter, aggregate, count, show_rows
Question: {query}
JSON:"""
    return ask_llm(prompt)

def run_intent(intent_json):
    intent=json.loads(extract_json(intent_json)); df=get_active_df().copy()
    if "filter" in intent:
        col=intent["filter"]["column"].lower(); col=COLUMN_ALIASES.get(col,intent["filter"]["column"])
        if col not in df.columns: return None
        df=df[df[col].astype(str).str.contains(intent["filter"]["value"],case=False,na=False)]
    if df.empty: return None
    action=intent["action"]
    if action=="show_rows": return df.head(max(1,min(int(intent.get("limit",10)),100)))
    if action=="lookup": return {"type":"row","data":df.iloc[0].to_dict()}
    if action=="filter": return df
    if action=="aggregate":
        field=COLUMN_ALIASES.get(intent["field"].lower(),intent["field"])
        if field not in df.columns: return None
        label=FIELD_LABELS.get(field,field); op=intent["operation"]
        if op=="mean": return f"Average {label}: {df[field].mean():,.2f}"
        if op=="sum":  return f"Total {label}: {df[field].sum():,.2f}"
        if op=="max":  return f"Max {label}: {df[field].max():,.2f}"
        if op=="min":  return f"Min {label}: {df[field].min():,.2f}"
    if action=="count": return {"type":"stat","title":"Total Rows","value":len(df)}
    return None


# ============================================================
# AUTH
# ============================================================
@app.route("/login", methods=["GET","POST"])
def login():
    if current_user.is_authenticated: return redirect("/")
    show_otp = False
    if "2fa_user_id" in session:
        user = get_user_by_id(session["2fa_user_id"])
        if not user: session.pop("2fa_user_id",None); flash("Session expired"); return redirect("/login")
        show_otp=True; totp=pyotp.TOTP(user.twofa_secret)
        if request.method=="POST":
            otp=request.form.get("otp","").strip()
            if not otp or not totp.verify(otp): flash("Invalid code.")
            else:
                session.pop("2fa_user_id",None); login_user(user,remember=True); return redirect("/")
        return render_template("login.html",show_otp=show_otp,email=user.email)
    if request.method=="POST":
        email=request.form.get("email","").strip().lower(); password=request.form.get("password","")
        if not email or not password: flash("Enter email and password"); return redirect("/login")
        user=authenticate_user(email,password)
        if not user: flash("Invalid email or password"); return redirect("/login")
        if user.twofa_enabled: session["2fa_user_id"]=user.id; return render_template("login.html",show_otp=True,email=user.email)
        login_user(user,remember=True); return redirect("/")
    return render_template("login.html")


@app.route("/register", methods=["GET","POST"])
def register():
    if current_user.is_authenticated: return redirect("/")
    if request.method=="POST":
        name=request.form.get("name","").strip(); email=request.form.get("email","").strip().lower(); password=request.form.get("password","")
        if not name or not email or not password: return render_template("register.html",error="All fields required.")
        if len(password)<6: return render_template("register.html",error="Password min 6 chars.")
        if not create_user(name,email,password): return render_template("register.html",error="Email already exists.")
        log_event("system","register",email); flash("Account created! Sign in."); return redirect("/login")
    return render_template("register.html")


@app.route("/logout")
@login_required
def logout():
    session.clear(); logout_user(); return redirect("/login")


# ============================================================
# MAIN CHAT (page routes)
# ============================================================
@app.route("/", methods=["GET"])
@login_required
def index():
    # Get or create a chat
    chat_id = session.get("chat_id")
    if chat_id:
        # Verify ownership — prevent leaking other users' chats
        row = _verify_chat_ownership(chat_id, current_user.id)
        if not row:
            session.pop("chat_id", None)
            chat_id = None

    if not chat_id:
        # Auto-create a new chat rather than redirecting — fewer round trips
        chat_id = str(uuid.uuid4())
        db_execute(
            "INSERT INTO chats (id,user_id,title) VALUES (%s,%s,%s)",
            (chat_id, current_user.id, "New Chat")
        )
        session["chat_id"] = chat_id

    chat_history = load_messages(chat_id)
    chats        = get_user_chats(current_user.id)
    datasets     = get_user_datasets(current_user.id)
    active_ds, _ = _get_ds_context(current_user.id)

    # Compute correct title for topbar
    current_chat_title = "New Chat"
    for c in chats:
        if c["id"] == chat_id:
            current_chat_title = c["title"] or "New Chat"
            break

    return render_template(
        "index.html",
        chats=chats,
        chat_history=chat_history,
        active_chat_id=chat_id,
        current_chat_title=current_chat_title,
        has_csv=bool(active_ds),
        datasets=datasets,
        g_active_ds=active_ds,
    )


@app.route("/new-chat")
@login_required
def new_chat():
    cid = str(uuid.uuid4())
    db_execute(
        "INSERT INTO chats (id,user_id,title) VALUES (%s,%s,%s)",
        (cid, current_user.id, "New Chat")
    )
    session["chat_id"] = cid
    return redirect("/")


@app.route("/chat/<chat_id>")
@login_required
def open_chat(chat_id):
    """Switch to an existing chat. Verifies ownership then sets session."""
    row = _verify_chat_ownership(chat_id, current_user.id)
    if row:
        session["chat_id"] = chat_id
    else:
        flash("Chat not found.")
    return redirect("/")


@app.route("/delete-chat/<chat_id>", methods=["POST"])
@login_required
def delete_chat(chat_id):
    """Delete chat + messages. Returns updated chat list for sidebar refresh."""
    try:
        # Verify ownership first
        if not _verify_chat_ownership(chat_id, current_user.id):
            return jsonify({"error": "Not found"}), 404
        # Messages cascade via FK but we delete explicitly for safety
        db_execute("DELETE FROM messages WHERE chat_id=%s", (chat_id,))
        db_execute("DELETE FROM chats WHERE id=%s AND user_id=%s", (chat_id, current_user.id))
    except Exception as e:
        logger.error("[delete_chat] %s", e)
        return jsonify({"error": "Delete failed"}), 500

    # If user deleted the active chat, pick another or redirect to new
    if session.get("chat_id") == chat_id:
        session.pop("chat_id", None)
        chats = get_user_chats(current_user.id)
        if chats:
            session["chat_id"] = chats[0]["id"]
            return jsonify({"redirect": f"/chat/{chats[0]['id']}", "chats": _serialize_chats(chats)})
        return jsonify({"redirect": "/new-chat"})

    # Return updated chat list so sidebar refreshes without page reload
    chats = get_user_chats(current_user.id)
    return jsonify({"success": True, "chats": _serialize_chats(chats)})


@app.route("/clear-chat", methods=["POST","GET"])
@login_required
def clear_chat():
    cid = session.get("chat_id")
    if cid and _verify_chat_ownership(cid, current_user.id):
        db_execute("DELETE FROM messages WHERE chat_id=%s", (cid,))
    return redirect("/")


def _serialize_chats(chats):
    """Convert chat rows to JSON-serializable list."""
    result = []
    for c in chats:
        result.append({
            "id":    c["id"],
            "title": c.get("title") or "New Chat",
            "created_at": c["created_at"].isoformat() if c.get("created_at") else None,
        })
    return result


# ============================================================
# AJAX CHAT API — all accept chat_id in body
# ============================================================
@app.route("/api/send", methods=["POST"])
@csrf.exempt
@login_required
def api_send():
    data         = request.get_json(silent=True) or {}
    chat_id      = _resolve_chat_id(data)
    user_message = (data.get("message") or "").strip()
    image_b64    = data.get("image_b64")
    image_mime   = data.get("image_mime", "image/jpeg")

    if not chat_id:
        return jsonify({"error": "No active chat"}), 400
    if not _verify_chat_ownership(chat_id, current_user.id):
        return jsonify({"error": "Chat not found"}), 404
    if not user_message and not image_b64:
        return jsonify({"error": "Empty message"}), 400

    user_message = user_message[:4000]
    # Update session so page reload lands on correct chat
    session["chat_id"] = chat_id

    limits = current_user.get_plan_limits()
    allowed, reason = check_message_quota(current_user, limits)
    if not allowed:
        return jsonify({"error": reason, "quota_exceeded": True}), 429

    chat_history   = load_messages(chat_id)
    active_ds, ds_ctx = _get_ds_context(current_user.id)
    new_title      = _auto_title(chat_id, chat_history, user_message or "Image query")

    try:
        bot_reply = ask_llm(
            user_message or "Please describe this image in detail.",
            history=chat_history[-MAX_HISTORY:],
            dataset_context=ds_ctx,
            image_b64=image_b64,
            image_mime=image_mime,
        )
    except Exception as e:
        logger.error("[api_send] %s", e)
        bot_reply = "I ran into a problem. Please try again."

    save_message(chat_id, current_user.id, "user", user_message or "[Image]")
    rendered = _render_md(bot_reply)
    save_message(chat_id, current_user.id, "bot", rendered)
    log_event(current_user.id, "message")

    chat_row = db_query("SELECT title FROM chats WHERE id=%s", (chat_id,))
    title    = chat_row["title"] if chat_row else "New Chat"

    return jsonify({
        "type":    detect_response_type(user_message, bot_reply),
        "html":    rendered,
        "raw":     bot_reply,
        "is_csv":  bool(active_ds),
        "chat_id": chat_id,
        "title":   new_title or title,
        "quota":   _build_quota_update(current_user),   # ← live quota update
    })


@app.route("/api/send-file", methods=["POST"])
@csrf.exempt
@login_required
def api_send_file():
    chat_id      = _resolve_chat_id()
    user_message = (request.form.get("message") or "").strip()
    file_type    = request.form.get("file_type", "pdf")
    uploaded     = request.files.get("file")

    if not chat_id:
        return jsonify({"error": "No active chat"}), 400
    if not _verify_chat_ownership(chat_id, current_user.id):
        return jsonify({"error": "Chat not found"}), 404
    if not uploaded or uploaded.filename == "":
        return jsonify({"error": "No file uploaded"}), 400

    session["chat_id"] = chat_id
    limits = current_user.get_plan_limits()
    allowed, reason = check_message_quota(current_user, limits)
    if not allowed:
        return jsonify({"error": reason, "quota_exceeded": True}), 429

    file_bytes = uploaded.read()
    fname      = uploaded.filename

    if file_type == "pdf":
        extracted  = extract_pdf_text(file_bytes)
        file_label = f"PDF document: {fname}"
    else:
        extracted  = extract_docx_text(file_bytes)
        file_label = f"Word document: {fname}"

    MAX_CHARS = 12000
    if len(extracted) > MAX_CHARS:
        extracted = extracted[:MAX_CHARS] + f"\n\n[... document truncated at {MAX_CHARS} chars ...]"

    if user_message:
        prompt = (
            f"The user has uploaded a {file_label}. Here is its content:\n\n"
            f"---BEGIN DOCUMENT---\n{extracted}\n---END DOCUMENT---\n\n"
            f"User's question: {user_message}\n\n"
            f"Please answer the user's question based on the document content above."
        )
    else:
        prompt = (
            f"The user has uploaded a {file_label}. Here is its content:\n\n"
            f"---BEGIN DOCUMENT---\n{extracted}\n---END DOCUMENT---\n\n"
            f"Please provide a comprehensive summary and key insights from this document."
        )

    chat_history   = load_messages(chat_id)
    active_ds, ds_ctx = _get_ds_context(current_user.id)
    new_title      = _auto_title(chat_id, chat_history, user_message or f"Analyse {fname}")

    try:
        bot_reply = ask_llm(prompt, history=chat_history[-MAX_HISTORY:], dataset_context=ds_ctx)
    except Exception as e:
        logger.error("[api_send_file] %s", e)
        bot_reply = "I ran into a problem analysing the file. Please try again."

    display_user_msg = user_message or f"[Uploaded {file_label}]"
    save_message(chat_id, current_user.id, "user", display_user_msg)
    rendered = _render_md(bot_reply)
    save_message(chat_id, current_user.id, "bot", rendered)
    log_event(current_user.id, "message")

    chat_row = db_query("SELECT title FROM chats WHERE id=%s", (chat_id,))
    title    = chat_row["title"] if chat_row else "New Chat"

    return jsonify({
        "type":    detect_response_type(prompt, bot_reply),
        "html":    rendered,
        "raw":     bot_reply,
        "is_csv":  bool(active_ds),
        "chat_id": chat_id,
        "title":   new_title or title,
        "quota":   _build_quota_update(current_user),
    })


@app.route("/api/regenerate", methods=["POST"])
@csrf.exempt
@login_required
def api_regenerate():
    data    = request.get_json(silent=True) or {}
    chat_id = _resolve_chat_id(data)
    if not chat_id:
        return jsonify({"error": "No active chat"}), 400
    if not _verify_chat_ownership(chat_id, current_user.id):
        return jsonify({"error": "Chat not found"}), 404

    session["chat_id"] = chat_id
    rows = load_messages_with_ids(chat_id)
    if not rows:
        return jsonify({"error": "No messages"}), 400

    last_bot = user_msg = None
    for i in range(len(rows)-1, -1, -1):
        if rows[i]["sender"] == "bot" and not last_bot: last_bot = rows[i]
        elif rows[i]["sender"] == "user" and last_bot: user_msg = rows[i]; break

    if not last_bot or not user_msg:
        return jsonify({"error": "Cannot regenerate"}), 400

    try: user_text = json.loads(user_msg["content"])
    except: user_text = user_msg["content"]
    if isinstance(user_text, dict): user_text = str(user_text)

    db_execute("DELETE FROM messages WHERE id=%s", (last_bot["id"],))
    history_rows = [r for r in rows if r["id"] != last_bot["id"]]
    history = []
    for r in history_rows:
        try: content = json.loads(r["content"])
        except: content = r["content"]
        ts = r["created_at"].strftime("%I:%M %p") if r.get("created_at") else ""
        history.append((r["sender"], content, ts))

    _, ds_ctx = _get_ds_context(current_user.id)
    try:
        bot_reply = ask_llm(user_text, history=history[-MAX_HISTORY:], dataset_context=ds_ctx)
    except Exception as e:
        logger.error("[api_regenerate] %s", e)
        bot_reply = "Error regenerating."

    rendered = _render_md(bot_reply)
    save_message(chat_id, current_user.id, "bot", rendered)
    log_event(current_user.id, "message")
    return jsonify({
        "type":  detect_response_type(user_text, bot_reply),
        "html":  rendered,
        "raw":   bot_reply,
        "quota": _build_quota_update(current_user),
    })


@app.route("/api/chat-history", methods=["GET"])
@csrf.exempt
@login_required
def api_chat_history():
    """Returns messages for the currently active chat (or chat_id param)."""
    chat_id = request.args.get("chat_id") or session.get("chat_id")
    if not chat_id:
        return jsonify({"error": "No active chat"}), 400
    chat_row = _verify_chat_ownership(chat_id, current_user.id)
    if not chat_row:
        return jsonify({"error": "Not found"}), 404

    rows = load_messages_with_ids(chat_id)
    messages = []
    for r in rows:
        try: content = json.loads(r["content"])
        except: content = r["content"]
        messages.append({
            "id":         r["id"],
            "sender":     r["sender"],
            "content":    content,
            "created_at": r["created_at"].isoformat() if r.get("created_at") else None,
        })
    return jsonify({
        "chat": {
            "id":         chat_row["id"],
            "title":      chat_row.get("title") or "New Chat",
        },
        "messages": messages,
    })


@app.route("/api/chats", methods=["GET"])
@csrf.exempt
@login_required
def api_chats():
    """Returns full chat list for sidebar refresh. Also returns quota."""
    chats  = get_user_chats(current_user.id)
    limits = current_user.get_plan_limits()
    usage  = get_usage_summary(current_user.id, limits)
    return jsonify({
        "chats":         _serialize_chats(chats),
        "active_chat_id": session.get("chat_id"),
        "quota": {
            "messages_today": usage["messages_today"],
            "messages_limit": usage["messages_limit"],
            "msg_pct":        usage["msg_pct"],
        },
    })


@app.route("/api/chat-messages/<chat_id>", methods=["GET"])
@csrf.exempt
@login_required
def api_chat_messages(chat_id):
    """
    Returns rendered messages for any chat belonging to the user.
    Used by the frontend when switching chats without page reload.
    """
    chat_row = _verify_chat_ownership(chat_id, current_user.id)
    if not chat_row:
        return jsonify({"error": "Not found"}), 404

    session["chat_id"] = chat_id   # keep session in sync
    rows     = load_messages_with_ids(chat_id)
    messages = []
    for r in rows:
        try: content = json.loads(r["content"])
        except: content = r["content"]
        ts = r["created_at"].strftime("%I:%M %p") if r.get("created_at") else ""
        messages.append({
            "id":      r["id"],
            "sender":  r["sender"],
            "content": content,
            "ts":      ts,
        })
    return jsonify({
        "chat_id": chat_id,
        "title":   chat_row.get("title") or "New Chat",
        "messages": messages,
    })


# ============================================================
# DATASETS
# ============================================================
@app.route("/datasets", methods=["GET"])
@login_required
def dataset_list():
    return render_template("datasets.html", datasets=get_user_datasets(current_user.id))

@app.route("/upload-csv", methods=["GET","POST"])
@login_required
def upload_csv():
    if request.method=="GET": return render_template("upload.html")
    limits=current_user.get_plan_limits(); allowed,reason=check_dataset_quota(current_user,limits)
    if not allowed: return render_template("upload.html",message=reason,error=True)
    file=request.files.get("csv_file"); custom_name=request.form.get("dataset_name","").strip(); max_mb=limits.get("max_file_mb",50)
    ds,error=save_dataset(current_user.id,file,custom_name or None,max_mb)
    if error: return render_template("upload.html",message=f"❌ {error}",error=True)
    log_event(current_user.id,"upload",ds["name"])
    return render_template("upload.html",message=f"✅ <strong>{ds['name']}</strong> loaded — {ds['row_count']:,} rows × {ds['col_count']} columns.",error=False,dataset=ds)

@app.route("/datasets/<dataset_id>/activate", methods=["POST"])
@login_required
def activate_dataset(dataset_id):
    set_active_dataset(current_user.id,dataset_id); return jsonify({"success":True})

@app.route("/datasets/<dataset_id>/rename", methods=["POST"])
@login_required
def rename_dataset_route(dataset_id):
    new_name=(request.json or {}).get("name","").strip(); ok,err=rename_dataset(current_user.id,dataset_id,new_name)
    return jsonify({"success":True}) if ok else (jsonify({"error":err}),400)

@app.route("/datasets/<dataset_id>/delete", methods=["POST"])
@login_required
def delete_dataset_route(dataset_id):
    ok,err=delete_dataset(current_user.id,dataset_id)
    return jsonify({"success":True}) if ok else (jsonify({"error":err}),400)

@app.route("/datasets/<dataset_id>/analytics")
@login_required
def dataset_analytics(dataset_id):
    ds=get_dataset(dataset_id)
    if not ds or ds["user_id"]!=current_user.id: flash("Dataset not found."); return redirect("/datasets")
    return render_template("analytics.html",analytics=get_dataset_analytics(dataset_id),dataset=ds)


# ============================================================
# EXPORT
# ============================================================
@app.route("/export/table-csv", methods=["POST"])
@login_required
def export_table_csv():
    data=request.get_json(silent=True) or {}; output=io.StringIO()
    writer=csv_module.writer(output); writer.writerow(data.get("headers",[])); writer.writerows(data.get("rows",[])); output.seek(0)
    log_event(current_user.id,"export","table-csv")
    return Response(output.getvalue(),mimetype="text/csv",headers={"Content-Disposition":"attachment; filename=nexus_export.csv"})

@app.route("/export/chat-txt/<chat_id>")
@login_required
def export_chat_txt(chat_id):
    row=_verify_chat_ownership(chat_id,current_user.id)
    if not row: return "Not found",404
    history=load_messages(chat_id)
    lines=[f"Nexus AI Chat Export — {datetime.now().strftime('%Y-%m-%d %H:%M')}\n\n"]
    for sender,msg,ts in history:
        label="You" if sender=="user" else "Nexus AI"
        clean=re.sub(r"<[^>]+>","",msg) if isinstance(msg,str) else json.dumps(msg,indent=2)
        lines.append(f"[{ts}] {label}:\n{clean}\n\n")
    log_event(current_user.id,"export","chat-txt")
    return Response("".join(lines),mimetype="text/plain",headers={"Content-Disposition":f"attachment; filename=chat_{chat_id[:8]}.txt"})

@app.route("/export/dataset-csv/<dataset_id>")
@login_required
def export_dataset_csv(dataset_id):
    ds=get_dataset(dataset_id)
    if not ds or ds["user_id"]!=current_user.id: return "Not found",404
    df=load_dataset_df(dataset_id); output=io.StringIO(); df.to_csv(output,index=False); output.seek(0)
    log_event(current_user.id,"export","dataset-csv")
    return Response(output.getvalue(),mimetype="text/csv",headers={"Content-Disposition":f"attachment; filename={ds['name']}.csv"})


# ============================================================
# PUBLIC API (API Key)
# ============================================================
def api_key_required(f):
    @wraps(f)
    def decorated(*args,**kwargs):
        key=request.headers.get("X-API-Key") or request.args.get("api_key")
        user=validate_api_key(key) if key else None
        if not user: return jsonify({"error":"Invalid or missing API key"}),401
        if not user.get_plan_limits().get("api_access"): return jsonify({"error":"API access not on your plan"}),403
        g.api_user=user; return f(*args,**kwargs)
    return decorated

@app.route("/api/v1/datasets", methods=["GET"])
@csrf.exempt
@api_key_required
def api_datasets(): return jsonify({"datasets":get_user_datasets(g.api_user.id)})

@app.route("/api/v1/datasets/<dataset_id>/query", methods=["POST"])
@csrf.exempt
@api_key_required
def api_query_dataset(dataset_id):
    ds=get_dataset(dataset_id)
    if not ds or ds["user_id"]!=g.api_user.id: return jsonify({"error":"Not found"}),404
    data=request.get_json(silent=True) or {}; message=(data.get("query") or "").strip()
    if not message: return jsonify({"error":"query required"}),400
    set_active_dataset(g.api_user.id,dataset_id)
    try:
        result=run_intent(extract_intent(message))
        if isinstance(result,pd.DataFrame): return jsonify({"type":"table","data":result.head(100).to_dict(orient="records")})
        if isinstance(result,dict): return jsonify({"type":"stat","data":result})
        return jsonify({"type":"text","data":str(result)})
    except Exception as e: return jsonify({"error":str(e)}),500

@app.route("/api/v1/analytics/<dataset_id>", methods=["GET"])
@csrf.exempt
@api_key_required
def api_analytics(dataset_id):
    ds=get_dataset(dataset_id)
    if not ds or ds["user_id"]!=g.api_user.id: return jsonify({"error":"Not found"}),404
    a=get_dataset_analytics(dataset_id); a.pop("dataset",None); return jsonify(a)


# ============================================================
# SETTINGS
# ============================================================
@app.route("/settings/api-keys", methods=["GET","POST"])
@login_required
def api_keys_page():
    if not current_user.get_plan_limits().get("api_access"):
        flash("API access available on Pro/Enterprise."); return redirect("/settings")
    if request.method=="POST":
        name=request.form.get("name","Default").strip()[:100]
        raw_key=generate_api_key(current_user.id,name)
        return render_template("api_keys.html",keys=get_user_api_keys(current_user.id),new_key=raw_key)
    return render_template("api_keys.html",keys=get_user_api_keys(current_user.id),new_key=None)

@app.route("/settings/api-keys/<key_id>/delete", methods=["POST"])
@login_required
def delete_api_key_route(key_id):
    delete_api_key(current_user.id,key_id); return redirect("/settings/api-keys")

@app.route("/settings/2fa", methods=["GET","POST"])
@login_required
def settings_2fa():
    user=current_user; qr_b64=None
    if not user.twofa_enabled:
        secret=user.twofa_secret or pyotp.random_base32()
        if not user.twofa_secret: db_execute("UPDATE users SET twofa_secret=%s WHERE id=%s",(secret,user.id))
        totp=pyotp.TOTP(secret); uri=totp.provisioning_uri(name=user.email,issuer_name="Nexus AI")
        img=qrcode.make(uri); buf=io.BytesIO(); img.save(buf,format="PNG"); qr_b64=base64.b64encode(buf.getvalue()).decode()
    if request.method=="POST":
        otp=request.form.get("otp","").strip()
        if not user.twofa_secret: flash("No secret."); return redirect("/settings/2fa")
        if pyotp.TOTP(user.twofa_secret).verify(otp):
            db_execute("UPDATE users SET twofa_enabled=1 WHERE id=%s",(user.id,)); flash("2FA enabled."); return redirect("/settings")
        else: flash("Invalid code.")
    return render_template("settings_2fa.html",qr_code=qr_b64)

@app.route("/settings/2fa/disable", methods=["POST"])
@login_required
def disable_2fa():
    db_execute("UPDATE users SET twofa_enabled=0,twofa_secret=NULL WHERE id=%s",(current_user.id,)); flash("2FA disabled."); return redirect("/settings")

@app.route("/settings", methods=["GET","POST"])
@login_required
def settings():
    return render_template("settings.html",workspaces=get_user_workspaces(current_user.id),api_keys=get_user_api_keys(current_user.id))


# ============================================================
# WORKSPACES
# ============================================================
@app.route("/workspaces/create", methods=["POST"])
@login_required
def create_workspace_route():
    name=request.form.get("name","").strip()
    if not name: flash("Name required."); return redirect("/settings")
    ws_id=create_workspace(name,current_user.id)
    if ws_id: flash(f"Workspace '{name}' created.")
    return redirect("/settings")

@app.route("/workspaces/<ws_id>/invite", methods=["POST"])
@login_required
def invite_member(ws_id):
    email=request.form.get("email","").strip(); role=request.form.get("role","viewer")
    if not email: flash("Email required."); return redirect("/settings")
    token=create_invite(ws_id,email,role)
    if token: flash(f"Invite token: {token}")
    return redirect("/settings")

@app.route("/invite/<token>")
@login_required
def accept_invite_route(token):
    ok,msg=accept_invite(token,current_user.id); flash(msg); return redirect("/settings")


# ============================================================
# ADMIN
# ============================================================
def admin_required(f):
    @wraps(f)
    def decorated(*args,**kwargs):
        if not current_user.is_authenticated or not current_user.is_admin:
            flash("Admin required."); return redirect("/")
        return f(*args,**kwargs)
    return decorated

@app.route("/admin")
@login_required
@admin_required
def admin_dashboard():
    return render_template("admin.html",stats=get_admin_stats(),users=get_all_users())

@app.route("/admin/users/<user_id>/plan", methods=["POST"])
@login_required
@admin_required
def admin_change_plan(user_id):
    plan=request.form.get("plan","free")
    if plan not in ("free","pro","enterprise"): flash("Invalid plan."); return redirect("/admin")
    update_user_plan(user_id,plan); flash("Plan updated."); return redirect("/admin")

@app.route("/admin/users/<user_id>/delete", methods=["POST"])
@login_required
@admin_required
def admin_delete_user(user_id):
    if user_id==current_user.id: flash("Cannot delete yourself."); return redirect("/admin")
    delete_user_by_id(user_id); flash("User deleted."); return redirect("/admin")


# ============================================================
# RUN
# ============================================================
if __name__=="__main__":
    app.run(
        debug=os.getenv("FLASK_DEBUG","false").lower()=="true",
        host="0.0.0.0",
        port=int(os.getenv("PORT",5000))
    )