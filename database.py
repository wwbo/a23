"""SQLite database for structured data storage."""
import sqlite3
import json
import os
import threading
from datetime import datetime, date, timedelta
from config import DB_PATH


class _JSONEncoder(json.JSONEncoder):
    """Custom JSON encoder that handles datetime and other special types."""
    def default(self, obj):
        if isinstance(obj, (datetime, date)):
            return obj.isoformat()
        if isinstance(obj, timedelta):
            return str(obj)
        if isinstance(obj, bytes):
            return obj.decode("utf-8", errors="replace")
        return super().default(obj)


def _dumps(obj, **kwargs):
    """JSON dumps with custom encoder for special types."""
    return json.dumps(obj, cls=_JSONEncoder, ensure_ascii=False, **kwargs)


# Thread-local connection: reuse one connection per thread
_local = threading.local()


def get_connection():
    conn = getattr(_local, "conn", None)
    if conn is not None:
        try:
            conn.execute("SELECT 1")
            return conn
        except Exception:
            _local.conn = None
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    _local.conn = conn
    return conn


def close_connection():
    """Close the current thread's DB connection."""
    conn = getattr(_local, "conn", None)
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass
        _local.conn = None


def init_db():
    conn = get_connection()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filename TEXT NOT NULL,
            file_type TEXT NOT NULL,
            upload_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            raw_text TEXT,
            summary TEXT
        );
        CREATE TABLE IF NOT EXISTS extracted_entities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            doc_id INTEGER REFERENCES documents(id),
            entity_type TEXT,
            entity_value TEXT,
            context TEXT,
            confidence REAL DEFAULT 1.0
        );
        CREATE TABLE IF NOT EXISTS spreadsheet_data (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            doc_id INTEGER REFERENCES documents(id),
            sheet_name TEXT,
            row_index INTEGER,
            col_headers TEXT,
            data_json TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_spreadsheet_doc_id ON spreadsheet_data(doc_id);
        CREATE INDEX IF NOT EXISTS idx_entities_doc_id ON extracted_entities(doc_id);
        CREATE INDEX IF NOT EXISTS idx_documents_filename ON documents(filename);
    """)
    conn.commit()


def check_document_exists(filename):
    """Check if a document with this filename already exists. Returns doc_id or None."""
    conn = get_connection()
    row = conn.execute("SELECT id FROM documents WHERE filename = ?", (filename,)).fetchone()
    return row["id"] if row else None


def delete_document_data(doc_id):
    """Delete all data associated with a document (for re-indexing)."""
    conn = get_connection()
    conn.execute("DELETE FROM extracted_entities WHERE doc_id = ?", (doc_id,))
    conn.execute("DELETE FROM spreadsheet_data WHERE doc_id = ?", (doc_id,))
    conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
    conn.commit()


def insert_document(filename, file_type, raw_text, summary=""):
    conn = get_connection()
    cur = conn.execute(
        "INSERT INTO documents (filename, file_type, raw_text, summary) VALUES (?, ?, ?, ?)",
        (filename, file_type, raw_text, summary)
    )
    doc_id = cur.lastrowid
    conn.commit()
    return doc_id


def insert_entity(doc_id, entity_type, entity_value, context="", confidence=1.0):
    conn = get_connection()
    conn.execute(
        "INSERT INTO extracted_entities (doc_id, entity_type, entity_value, context, confidence) VALUES (?, ?, ?, ?, ?)",
        (doc_id, entity_type, entity_value, context, confidence)
    )
    conn.commit()


def insert_entities_batch(doc_id, entities):
    """Batch insert multiple entities in a single transaction."""
    if not entities:
        return
    conn = get_connection()
    conn.executemany(
        "INSERT INTO extracted_entities (doc_id, entity_type, entity_value, context, confidence) VALUES (?, ?, ?, ?, ?)",
        [(doc_id, e.get("type", ""), e.get("value", ""), e.get("context", ""), 1.0) for e in entities[:50]]
    )
    conn.commit()


def insert_spreadsheet_rows(doc_id, sheet_name, col_headers, rows):
    """Insert multiple rows of spreadsheet data using batch insert."""
    if not rows:
        return
    conn = get_connection()
    headers_json = _dumps(col_headers)
    conn.executemany(
        "INSERT INTO spreadsheet_data (doc_id, sheet_name, row_index, col_headers, data_json) VALUES (?, ?, ?, ?, ?)",
        [(doc_id, sheet_name, idx, headers_json, _dumps(row)) for idx, row in enumerate(rows)]
    )
    conn.commit()


def query_spreadsheet(keyword=None, sheet_name=None, filters=None):
    """Query spreadsheet data with optional filters.
    filters: dict of {column_name: value} for exact matching.
    Pushes keyword, sheet_name, and filter values to SQL WHERE for coarse filtering,
    then does precise matching in Python for filters that require JSON header parsing.
    """
    conn = get_connection()
    # Build WHERE clause to push filtering to SQL when possible
    conditions = []
    params = []
    if sheet_name:
        conditions.append("s.sheet_name = ?")
        params.append(sheet_name)
    if keyword:
        conditions.append("s.data_json LIKE ?")
        params.append(f"%{keyword}%")
    # Coarse filter: filter values via LIKE to reduce rows before Python-side matching
    if filters:
        for v in filters.values():
            if v is not None and str(v).strip():
                conditions.append("s.data_json LIKE ?")
                params.append(f"%{str(v).strip()}%")
    where = " WHERE " + " AND ".join(conditions) if conditions else ""
    rows = conn.execute(
        f"SELECT s.*, d.filename FROM spreadsheet_data s JOIN documents d ON s.doc_id = d.id{where}",
        params
    ).fetchall()

    results = []
    for row in rows:
        data = json.loads(row["data_json"])
        headers = json.loads(row["col_headers"])

        # Precise filter matching: verify column name + cell value
        match = True
        if filters:
            for k, v in filters.items():
                matched_col = False
                for h_idx, h in enumerate(headers):
                    if h and k.strip() in str(h).strip():
                        cell_val = data[h_idx] if h_idx < len(data) else None
                        if cell_val is not None and str(v).strip() in str(cell_val).strip():
                            matched_col = True
                            break
                if not matched_col:
                    match = False
                    break

        if match:
            row_dict = {}
            for h_idx, h in enumerate(headers):
                if h is not None and h_idx < len(data):
                    row_dict[str(h)] = data[h_idx]
            results.append({
                "filename": row["filename"],
                "sheet_name": row["sheet_name"],
                "row_index": row["row_index"],
                "data": row_dict
            })
    return results


def get_all_documents():
    conn = get_connection()
    rows = conn.execute("SELECT id, filename, file_type, upload_time, summary FROM documents").fetchall()
    return [dict(r) for r in rows]


def get_entities_by_doc(doc_id):
    conn = get_connection()
    rows = conn.execute("SELECT * FROM extracted_entities WHERE doc_id = ?", (doc_id,)).fetchall()
    return [dict(r) for r in rows]


def get_document_by_id(doc_id):
    conn = get_connection()
    row = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
    return dict(row) if row else None


def search_spreadsheet_sql(query_text=None, query_terms=None, doc_ids=None, match_all=False):
    """Full-text search across all spreadsheet data.
    Args:
        query_text: single search term (for backward compatibility)
        query_terms: list of search terms, combined with OR (default) or AND
        doc_ids: optional list of document IDs to restrict search scope
        match_all: if True, use AND logic (row must match ALL terms);
                   if False (default), use OR logic (row matches ANY term).
    Returns deduplicated list of matching rows.
    """
    conn = get_connection()
    if query_terms:
        terms = [t for t in query_terms if t and t.strip()]
    elif query_text:
        terms = [query_text]
    else:
        return []

    joiner = " AND " if match_all else " OR "
    conditions = joiner.join(["s.data_json LIKE ?"] * len(terms))
    params = [f"%{t}%" for t in terms]
    if doc_ids:
        placeholders = ",".join("?" * len(doc_ids))
        conditions = f"({conditions}) AND s.doc_id IN ({placeholders})"
        params.extend(doc_ids)
    rows = conn.execute(
        f"SELECT s.*, d.filename FROM spreadsheet_data s JOIN documents d ON s.doc_id = d.id WHERE {conditions}",
        params
    ).fetchall()

    seen = set()
    results = []
    for row in rows:
        data = json.loads(row["data_json"])
        headers = json.loads(row["col_headers"])
        row_dict = {}
        for h_idx, h in enumerate(headers):
            if h is not None and h_idx < len(data):
                row_dict[str(h)] = data[h_idx]
        key = json.dumps(row_dict, ensure_ascii=False)
        if key not in seen:
            seen.add(key)
            results.append({
                "filename": row["filename"],
                "sheet_name": row["sheet_name"],
                "row_index": row["row_index"],
                "data": row_dict
            })
    return results


def search_raw_text(query_text, context_chars=500, doc_ids=None):
    """Search documents.raw_text for query_text and return matching text snippets.
    Used as fallback when spreadsheet_data has no results (e.g. for docx without tables).
    """
    conn = get_connection()
    if doc_ids:
        placeholders = ",".join("?" * len(doc_ids))
        rows = conn.execute(
            f"SELECT id, filename, raw_text FROM documents WHERE raw_text LIKE ? AND id IN ({placeholders})",
            [f"%{query_text}%"] + list(doc_ids),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT id, filename, raw_text FROM documents WHERE raw_text LIKE ?",
            (f"%{query_text}%",)
        ).fetchall()
    results = []
    for row in rows:
        raw = row["raw_text"] or ""
        # Extract snippets around each match
        lower_raw = raw.lower()
        lower_q = query_text.lower()
        start = 0
        snippets = []
        while True:
            pos = lower_raw.find(lower_q, start)
            if pos == -1:
                break
            snippet_start = max(0, pos - context_chars)
            snippet_end = min(len(raw), pos + len(query_text) + context_chars)
            snippets.append(raw[snippet_start:snippet_end])
            start = pos + len(query_text)
            if len(snippets) >= 3:
                break
        for snippet in snippets:
            results.append({
                "filename": row["filename"],
                "sheet_name": "_raw_text",
                "row_index": 0,
                "data": {"来源": row["filename"], "内容": snippet}
            })
    return results


# Initialize DB on import
init_db()
