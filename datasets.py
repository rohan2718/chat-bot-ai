"""
datasets.py — Dataset management service: upload, list, rename, delete, switch.
FIXES:
  - All DB connections properly closed in finally blocks
  - file_storage.seek() safely handled with try/except
  - _column_meta handles edge-case dtypes gracefully
  - load_dataset_df raises clear FileNotFoundError
  - rename_dataset returns consistent (bool, str|None) tuple
"""
import os
import uuid
import json
import logging
import pandas as pd
from werkzeug.utils import secure_filename
from db import get_db, db_query, db_execute

logger = logging.getLogger(__name__)

UPLOAD_FOLDER = os.getenv("UPLOAD_FOLDER", "uploads")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

ALLOWED_EXTENSIONS = {"csv"}
MAX_FILE_MB_DEFAULT = 50


# ── Helpers ────────────────────────────────────────────────────────────────
def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def _column_meta(df: pd.DataFrame) -> str:
    """Return JSON describing each column: name, dtype, nulls, sample."""
    meta = []
    for col in df.columns:
        series = df[col]
        dtype  = str(series.dtype)
        nulls  = int(series.isna().sum())
        is_num = pd.api.types.is_numeric_dtype(series)
        entry  = {
            "name":    col,
            "dtype":   dtype,
            "nulls":   nulls,
            "numeric": is_num,
        }
        if is_num:
            non_null = series.dropna()
            entry["min"]  = round(float(non_null.min()), 2) if len(non_null) else None
            entry["max"]  = round(float(non_null.max()), 2) if len(non_null) else None
            entry["mean"] = round(float(non_null.mean()), 2) if len(non_null) else None
        else:
            try:
                top = series.value_counts().head(5).to_dict()
                entry["top_values"] = {str(k): int(v) for k, v in top.items()}
            except Exception:
                entry["top_values"] = {}
        meta.append(entry)
    return json.dumps(meta)


# ── Core operations ────────────────────────────────────────────────────────
def save_dataset(user_id: str, file_storage, custom_name: str = None, max_mb: int = MAX_FILE_MB_DEFAULT):
    """
    Validate, save, and register a CSV dataset.
    Returns (dataset_row_dict, error_message).
    """
    if not file_storage or file_storage.filename == "":
        return None, "No file selected."

    if not allowed_file(file_storage.filename):
        return None, "Only .csv files are allowed."

    # Size check (content_length may be 0 for chunked uploads)
    try:
        file_storage.seek(0, 2)
        size_bytes = file_storage.tell()
        file_storage.seek(0)
    except Exception:
        size_bytes = 0

    max_bytes = max_mb * 1024 * 1024
    if size_bytes and size_bytes > max_bytes:
        return None, f"File too large. Max {max_mb} MB allowed."

    dataset_id   = str(uuid.uuid4())
    safe_name    = secure_filename(file_storage.filename)
    file_path    = os.path.join(UPLOAD_FOLDER, f"{user_id}_{dataset_id}_{safe_name}")

    try:
        file_storage.save(file_path)

        # Re-check size from disk when streaming upload
        actual_size = os.path.getsize(file_path)
        if actual_size > max_bytes:
            _safe_remove(file_path)
            return None, f"File too large. Max {max_mb} MB allowed."

        df          = pd.read_csv(file_path)
        df.columns  = [c.strip() for c in df.columns]
        row_count   = len(df)
        col_count   = len(df.columns)
        col_meta    = _column_meta(df)
        display_name = custom_name or safe_name.replace("_", " ").replace(".csv", "").strip()

        # Deactivate all other datasets for this user
        db_execute(
            "UPDATE datasets SET is_active = 0 WHERE user_id = %s",
            (user_id,)
        )

        db_execute(
            """
            INSERT INTO datasets
                (id, user_id, name, original_name, file_path, row_count, col_count,
                 file_size, column_meta, is_active)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 1)
            """,
            (dataset_id, user_id, display_name, safe_name, file_path,
             row_count, col_count, actual_size, col_meta),
        )

        return get_dataset(dataset_id), None

    except pd.errors.ParserError:
        _safe_remove(file_path)
        return None, "Could not parse CSV. Ensure the file is valid UTF-8 with headers."
    except Exception as e:
        _safe_remove(file_path)
        logger.error("[save_dataset] %s", e)
        return None, f"Upload failed: {str(e)}"


def get_dataset(dataset_id: str):
    return db_query("SELECT * FROM datasets WHERE id = %s", (dataset_id,))


def get_user_datasets(user_id: str):
    db = get_db()
    cursor = db.cursor(dictionary=True)
    try:
        cursor.execute(
            "SELECT id, name, original_name, row_count, col_count, file_size, is_active, created_at "
            "FROM datasets WHERE user_id = %s ORDER BY created_at DESC",
            (user_id,)
        )
        return cursor.fetchall()
    except Exception as e:
        logger.error("[get_user_datasets] %s", e)
        return []
    finally:
        cursor.close()
        db.close()


def get_active_dataset(user_id: str):
    return db_query(
        "SELECT * FROM datasets WHERE user_id = %s AND is_active = 1 LIMIT 1",
        (user_id,)
    )


def set_active_dataset(user_id: str, dataset_id: str):
    db_execute("UPDATE datasets SET is_active = 0 WHERE user_id = %s", (user_id,))
    return db_execute(
        "UPDATE datasets SET is_active = 1 WHERE id = %s AND user_id = %s",
        (dataset_id, user_id)
    )


def rename_dataset(user_id: str, dataset_id: str, new_name: str):
    new_name = new_name.strip()[:255]
    if not new_name:
        return False, "Name cannot be empty."
    ok = db_execute(
        "UPDATE datasets SET name = %s WHERE id = %s AND user_id = %s",
        (new_name, dataset_id, user_id)
    )
    # FIX: consistent return tuple — (bool, str|None)
    return (True, None) if ok else (False, "Failed to rename.")


def delete_dataset(user_id: str, dataset_id: str):
    row = db_query(
        "SELECT file_path FROM datasets WHERE id = %s AND user_id = %s",
        (dataset_id, user_id)
    )
    if not row:
        return False, "Dataset not found."

    _safe_remove(row["file_path"])
    ok = db_execute(
        "DELETE FROM datasets WHERE id = %s AND user_id = %s",
        (dataset_id, user_id)
    )
    return (True, None) if ok else (False, "Delete failed.")


def load_dataset_df(dataset_id: str) -> pd.DataFrame:
    row = db_query("SELECT file_path FROM datasets WHERE id = %s", (dataset_id,))
    if not row:
        raise FileNotFoundError(f"Dataset {dataset_id} not found in DB.")
    if not os.path.exists(row["file_path"]):
        raise FileNotFoundError(f"Dataset file missing: {row['file_path']}")
    df = pd.read_csv(row["file_path"])
    df.columns = [c.strip() for c in df.columns]
    return df


def get_dataset_analytics(dataset_id: str) -> dict:
    """Return full analytics dict for the dataset."""
    row = db_query(
        "SELECT * FROM datasets WHERE id = %s", (dataset_id,)
    )
    if not row:
        return {}

    try:
        col_meta = json.loads(row.get("column_meta") or "[]")
    except (json.JSONDecodeError, TypeError):
        col_meta = []

    try:
        df = load_dataset_df(dataset_id)
    except Exception as e:
        logger.error("[get_dataset_analytics] %s", e)
        return {"dataset": row, "col_meta": col_meta, "error": str(e)}

    numeric_cols = [c for c in col_meta if c.get("numeric")]
    cat_cols     = [c for c in col_meta if not c.get("numeric")]

    # Missing value summary
    missing = {c["name"]: c["nulls"] for c in col_meta if c.get("nulls", 0) > 0}

    # Auto insights
    insights = []
    if numeric_cols:
        highest = max(numeric_cols, key=lambda c: c.get("mean") or 0)
        insights.append(
            f"Highest average numeric column: **{highest['name']}** "
            f"(avg {highest.get('mean', 'N/A')})"
        )
    if cat_cols:
        most_diverse = max(cat_cols, key=lambda c: len(c.get("top_values", {})))
        insights.append(
            f"Most diverse categorical column: **{most_diverse['name']}**"
        )
    if missing:
        insights.append(f"{len(missing)} column(s) have missing values.")
    if row.get("row_count", 0) > 10000:
        insights.append("Large dataset detected — consider filtering before aggregating.")

    return {
        "dataset":      row,
        "col_meta":     col_meta,
        "numeric_cols": numeric_cols,
        "cat_cols":     cat_cols,
        "missing":      missing,
        "insights":     insights,
        "row_count":    row.get("row_count", 0),
        "col_count":    row.get("col_count", 0),
    }


# ── Internal ───────────────────────────────────────────────────────────────
def _safe_remove(path):
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except Exception as e:
        logger.warning("[_safe_remove] %s", e)