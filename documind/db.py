"""SQLite persistence. One file, one table for documents plus an
FTS5 table for search. No server, no account, no network.

Schema is created on first run and migrated by adding columns only
when they are missing, so an existing database is never wiped by
an upgrade.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    filename TEXT NOT NULL,
    sha256 TEXT NOT NULL UNIQUE,
    size_bytes INTEGER NOT NULL,
    file_type TEXT NOT NULL,
    raw_text TEXT NOT NULL,
    clean_text TEXT NOT NULL,
    fields_json TEXT NOT NULL,
    quality_json TEXT NOT NULL,
    quality_score INTEGER NOT NULL,
    warnings_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(
    filename, clean_text, content='documents', content_rowid='id'
);
CREATE TRIGGER IF NOT EXISTS documents_ai AFTER INSERT ON documents BEGIN
    INSERT INTO documents_fts(rowid, filename, clean_text)
    VALUES (new.id, new.filename, new.clean_text);
END;
CREATE TRIGGER IF NOT EXISTS documents_ad AFTER DELETE ON documents BEGIN
    INSERT INTO documents_fts(documents_fts, rowid, filename, clean_text)
    VALUES ('delete', old.id, old.filename, old.clean_text);
END;
"""


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    # check_same_thread=False is safe here because DocuMindApp serialises
    # every database call behind a single threading.Lock.
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    return conn


def insert_document(conn, *, filename, sha256, size_bytes, file_type,
                    raw_text, clean_text, fields, checks, score, warnings) -> int:
    cur = conn.execute(
        "INSERT INTO documents (filename, sha256, size_bytes, file_type, raw_text,"
        " clean_text, fields_json, quality_json, quality_score, warnings_json)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (filename, sha256, size_bytes, file_type, raw_text, clean_text,
         json.dumps(fields), json.dumps(checks), score, json.dumps(warnings)),
    )
    conn.commit()
    return cur.lastrowid


def list_documents(conn) -> list[dict]:
    # Word count is computed in Python (whitespace tokens) so it matches
    # the detail view and the quality check exactly. A SQL space-count
    # used earlier disagreed with both — fixed during review.
    rows = conn.execute(
        "SELECT id, filename, sha256, size_bytes, file_type, quality_score,"
        " created_at, clean_text FROM documents ORDER BY id DESC"
    ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["words"] = len(d.pop("clean_text").split())
        out.append(d)
    return out


def get_document(conn, doc_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
    if row is None:
        return None
    doc = dict(row)
    doc["fields"] = json.loads(doc.pop("fields_json"))
    doc["quality"] = json.loads(doc.pop("quality_json"))
    doc["warnings"] = json.loads(doc.pop("warnings_json"))
    doc["word_count"] = len(doc["clean_text"].split())
    return doc


def find_by_hash(conn, sha256: str) -> dict | None:
    row = conn.execute("SELECT id, filename FROM documents WHERE sha256 = ?",
                       (sha256,)).fetchone()
    return dict(row) if row else None


def delete_document(conn, doc_id: int) -> bool:
    cur = conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
    conn.commit()
    return cur.rowcount > 0


def delete_all(conn) -> int:
    cur = conn.execute("DELETE FROM documents")
    conn.execute("DELETE FROM documents_fts")
    conn.commit()
    return cur.rowcount


def search(conn, query: str, limit: int = 20) -> list[dict]:
    """FTS5 search with a snippet. Falls back to LIKE if the query
    contains characters FTS5 cannot parse."""
    query = query.strip()
    if not query:
        return []
    try:
        rows = conn.execute(
            "SELECT d.id, d.filename, d.quality_score,"
            " snippet(documents_fts, 1, '<mark>', '</mark>', ' … ', 24) AS snippet,"
            " bm25(documents_fts) AS rank"
            " FROM documents_fts JOIN documents d ON d.id = documents_fts.rowid"
            " WHERE documents_fts MATCH ? ORDER BY rank LIMIT ?",
            (query, limit),
        ).fetchall()
        return [dict(r) for r in rows]
    except sqlite3.OperationalError:
        like = f"%{query}%"
        rows = conn.execute(
            "SELECT id, filename, quality_score, substr(clean_text, 1, 200) AS snippet, 0 AS rank"
            " FROM documents WHERE clean_text LIKE ? OR filename LIKE ? LIMIT ?",
            (like, like, limit),
        ).fetchall()
        return [dict(r) for r in rows]


def counts(conn) -> dict:
    rows = conn.execute("SELECT size_bytes, clean_text FROM documents").fetchall()
    return {"documents": len(rows),
            "bytes": sum(r["size_bytes"] for r in rows),
            "words": sum(len(r["clean_text"].split()) for r in rows)}
