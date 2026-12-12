"""DocuMind HTTP server. Python standard library only.

Run:  python3 run.py        (then open http://127.0.0.1:8765)

Local only: binds 127.0.0.1, makes no outbound requests, stores
everything in data/documind.db under the project folder. Deleting
data (Settings → Delete all my data) removes the database rows;
uploaded files are never kept on disk separately — the text lives
only in that local database, so deleting the rows deletes the data.
"""
from __future__ import annotations

import csv
import hashlib
import html
import io
import json
import re
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import db as dbmod
from . import processing as proc
from .parsing import ALLOWED_EXTENSIONS, MAX_FILE_BYTES, extension_of, extract_text

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "documind.db"

SAFE_FILENAME = re.compile(r"[^A-Za-z0-9._\- ]+")


def safe_filename(name: str) -> str:
    name = unquote(name or "document").rsplit("/", 1)[-1].rsplit("\\", 1)[-1].strip()
    name = SAFE_FILENAME.sub("_", name) or "document"
    return name[:120]


def public_doc(row: dict) -> dict:
    return {
        "id": row["id"], "filename": row["filename"], "size_bytes": row["size_bytes"],
        "file_type": row["file_type"], "quality_score": row["quality_score"],
        "created_at": row["created_at"], "words": row.get("words", 0),
        "sha256": row["sha256"][:12],
    }


class DocuMindApp:
    def __init__(self, db_path: Path = DB_PATH):
        self.conn = dbmod.connect(db_path)
        # One connection shared across threads: SQLite + a lock is enough
        # for this single-user local tool. Keep it simple and correct.
        import threading
        self.lock = threading.Lock()

    # -- documents ------------------------------------------------------
    def upload(self, filename: str, data: bytes) -> tuple[int, dict]:
        filename = safe_filename(filename)
        ext = extension_of(filename)
        if ext not in ALLOWED_EXTENSIONS:
            return 400, {"error": f"Unsupported file type '{ext or '(none)'}'. DocuMind reads .txt, .md, .csv, .json, .docx and text-based .pdf files."}
        if len(data) > MAX_FILE_BYTES:
            return 413, {"error": "That file is over the 10 MB limit. Split it into smaller files and try again."}
        if not data:
            return 400, {"error": "That file is empty (0 bytes). Choose a file with text in it."}
        sha = hashlib.sha256(data).hexdigest()
        with self.lock:
            existing = dbmod.find_by_hash(self.conn, sha)
            if existing:
                return 409, {"error": "This exact file is already in DocuMind.",
                             "existing_id": existing["id"], "existing_filename": existing["filename"]}
            try:
                raw_text, warnings = extract_text(data, filename)
            except ValueError as exc:
                return 400, {"error": str(exc)}
            clean = proc.clean_text(raw_text)
            if not clean:
                return 400, {"error": "No readable text was found in this file. Scanned-image PDFs cannot be read — DocuMind does not do OCR."}
            fields = proc.extract_fields(clean)
            checks = proc.quality_checks(clean, filename, fields)
            score = proc.quality_score(checks)
            doc_id = dbmod.insert_document(
                self.conn, filename=filename, sha256=sha, size_bytes=len(data),
                file_type=ext, raw_text=raw_text, clean_text=clean,
                fields=fields, checks=checks, score=score, warnings=warnings)
            doc = dbmod.get_document(self.conn, doc_id)
        return 201, {"id": doc_id, "filename": filename, "quality_score": score,
                     "words": doc["word_count"], "warnings": warnings,
                     "quality": checks}

    def list_docs(self) -> list[dict]:
        with self.lock:
            return [public_doc(r) for r in dbmod.list_documents(self.conn)]

    def get_doc(self, doc_id: int) -> dict | None:
        with self.lock:
            doc = dbmod.get_document(self.conn, doc_id)
        if not doc:
            return None
        return {
            "id": doc["id"], "filename": doc["filename"], "size_bytes": doc["size_bytes"],
            "file_type": doc["file_type"], "quality_score": doc["quality_score"],
            "created_at": doc["created_at"], "words": doc["word_count"],
            "raw_text": doc["raw_text"][:20000],
            "clean_text": doc["clean_text"][:20000],
            "fields": doc["fields"], "quality": doc["quality"],
            "warnings": doc["warnings"], "top_terms": proc.top_terms(doc["clean_text"]),
        }

    def duplicates_for(self, doc_id: int) -> tuple[int, dict]:
        with self.lock:
            doc = dbmod.get_document(self.conn, doc_id)
            if not doc:
                return 404, {"error": "Document not found."}
            others = dbmod.list_documents(self.conn)
            base = proc.shingles(doc["clean_text"])
            results = []
            for other in others:
                if other["id"] == doc_id:
                    continue
                other_doc = dbmod.get_document(self.conn, other["id"])
                sim = proc.jaccard(base, proc.shingles(other_doc["clean_text"]))
                if sim >= 0.30:
                    results.append({"id": other["id"], "filename": other["filename"],
                                    "similarity_pct": round(100 * sim, 1)})
            results.sort(key=lambda r: -r["similarity_pct"])
        return 200, {"document_id": doc_id, "filename": doc["filename"], "duplicates": results,
                     "note": "Similarity is the share of 5-word phrases the two documents have in common. 100% means identical text; below 30% is not listed."}

    # -- search / ask / compare ----------------------------------------
    def search(self, query: str) -> dict:
        if not query or not query.strip():
            return {"query": query, "results": [], "message": "Type a word or phrase to search your documents."}
        if len(query) > 200:
            return {"query": query, "results": [], "message": "That search is too long — keep it under 200 characters."}
        with self.lock:
            results = dbmod.search(self.conn, query)
        return {"query": query, "results": results,
                "message": f"{len(results)} document(s) matched." if results else "No documents matched. Try a word that appears in the document itself."}

    def ask(self, question: str) -> dict:
        if not question or not question.strip():
            return {"answer": None, "evidence": [], "message": "Type a question first."}
        if len(question) > 500:
            return {"answer": None, "evidence": [], "message": "Keep the question under 500 characters."}
        with self.lock:
            rows = dbmod.list_documents(self.conn)
            docs = [dbmod.get_document(self.conn, r["id"]) for r in rows]
        if not docs:
            return {"answer": None, "evidence": [],
                    "message": "There are no documents yet. Upload a document first, then ask about it."}
        return proc.answer_question(question, docs)

    def compare(self, a_id: int, b_id: int) -> tuple[int, dict]:
        if a_id == b_id:
            return 400, {"error": "Pick two different documents to compare."}
        with self.lock:
            a = dbmod.get_document(self.conn, a_id)
            b = dbmod.get_document(self.conn, b_id)
        if not a or not b:
            return 404, {"error": "One of those documents was not found. It may have been deleted."}
        return 200, proc.compare_docs(a, b)

    # -- exports / deletion --------------------------------------------
    def export(self, fmt: str) -> tuple[int, str, str, bytes]:
        with self.lock:
            rows = dbmod.list_documents(self.conn)
            docs = [dbmod.get_document(self.conn, r["id"]) for r in rows]
        if fmt == "json":
            payload = [{"id": d["id"], "filename": d["filename"], "quality_score": d["quality_score"],
                        "fields": d["fields"], "quality": d["quality"],
                        "clean_text": d["clean_text"]} for d in docs]
            return 200, "application/json", "documind-export.json", json.dumps(payload, indent=2).encode()
        if fmt == "csv":
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["document", "quality_score", "dates", "amounts", "emails", "references"])
            for d in docs:
                f = d["fields"]
                w.writerow([d["filename"], d["quality_score"], "; ".join(f["dates"]),
                            "; ".join(f["amounts"]), "; ".join(f["emails"]), "; ".join(f["references"])])
            return 200, "text/csv", "documind-export.csv", buf.getvalue().encode()
        if fmt == "md":
            lines = ["# DocuMind report", "", f"Documents: {len(docs)}", ""]
            for d in docs:
                lines += [f"## {d['filename']}",
                          f"Quality score: {d['quality_score']}/100 — "
                          f"pass = full marks, warn = half, fail = 0, averaged over {len(d['quality'])} checks.",
                          "", f"Dates: {', '.join(d['fields']['dates']) or 'none found'}",
                          f"Amounts: {', '.join(d['fields']['amounts']) or 'none found'}",
                          f"References: {', '.join(d['fields']['references']) or 'none found'}", ""]
            return 200, "text/markdown", "documind-report.md", "\n".join(lines).encode()
        return 400, "application/json", "error.json", json.dumps({"error": "Choose csv, json or md."}).encode()

    def delete_doc(self, doc_id: int) -> bool:
        with self.lock:
            return dbmod.delete_document(self.conn, doc_id)

    def delete_all(self, confirm: str) -> tuple[int, dict]:
        if confirm != "DELETE":
            return 400, {"error": "To delete everything, type DELETE exactly. Nothing was deleted."}
        with self.lock:
            n = dbmod.delete_all(self.conn)
        return 200, {"deleted": n, "message": f"Deleted {n} document(s). Your local database is now empty."}

    def stats(self) -> dict:
        with self.lock:
            return dbmod.counts(self.conn)

    def load_samples(self) -> tuple[int, dict]:
        """Load the fictional sample documents shipped in tests/samples/.
        Uses the same upload path (and duplicate check) as a real upload,
        so loading twice does not create copies."""
        samples_dir = BASE_DIR / "tests" / "samples"
        if not samples_dir.is_dir():
            return 404, {"error": "Sample documents were not found in tests/samples/."}
        loaded, skipped = 0, []
        for path in sorted(samples_dir.iterdir()):
            if path.suffix.lower() not in ALLOWED_EXTENSIONS or not path.is_file():
                continue
            status, payload = self.upload(path.name, path.read_bytes())
            if status == 201:
                loaded += 1
            elif status == 409:
                skipped.append(path.name)
            else:
                return status, payload
        if loaded == 0 and skipped:
            return 200, {"loaded": 0, "message": "Sample documents are already loaded — no duplicates were created."}
        return 200, {"loaded": loaded,
                     "message": f"Loaded {loaded} sample document(s)." + (f" {len(skipped)} already present." if skipped else "")}


# ----------------------------------------------------------------------
# HTTP layer — thin: parse the request, call DocuMindApp, send JSON/HTML.
# ----------------------------------------------------------------------

def _parse_multipart(body: bytes, boundary: bytes):
    """Return (filename, file_bytes) for the first file part, or None.
    Only the 'file' field is read; other fields are ignored."""
    parts = body.split(b"--" + boundary)
    for part in parts:
        if b'Content-Disposition:' not in part:
            continue
        header, _, content = part.partition(b"\r\n\r\n")
        if b'filename="' not in header:
            continue
        m = re.search(rb'filename="([^"]*)"', header)
        if not m:
            continue
        filename = m.group(1).decode("utf-8", errors="replace")
        # Strip the trailing CRLF before the next boundary.
        if content.endswith(b"\r\n"):
            content = content[:-2]
        return filename, content
    return None


class Handler(BaseHTTPRequestHandler):
    app: DocuMindApp  # set by serve()
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # keep the console quiet
        pass

    def _send_json(self, status: int, payload):
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_text(self, status: int, content_type: str, data: bytes, filename: str = ""):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None
        if length > 100_000:
            return None
        raw = self.rfile.read(length) if length else b""
        try:
            return json.loads(raw.decode()) if raw else {}
        except (json.JSONDecodeError, UnicodeDecodeError):
            return None

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        try:
            if path == "/":
                self._send_text(200, "text/html; charset=utf-8", (STATIC_DIR / "index.html").read_bytes())
            elif path.startswith("/static/"):
                name = path[len("/static/"):]
                if name not in {"styles.css", "app.js"} or "/" in name or ".." in name:
                    self._send_json(404, {"error": "Not found."})
                    return
                ctype = "text/css; charset=utf-8" if name.endswith(".css") else "text/javascript; charset=utf-8"
                self._send_text(200, ctype, (STATIC_DIR / name).read_bytes())
            elif path == "/api/health":
                self._send_json(200, {"ok": True, "version": "1.0.0", "storage": "local SQLite, no external services"})
            elif path == "/api/stats":
                self._send_json(200, self.app.stats())
            elif path == "/api/documents":
                self._send_json(200, self.app.list_docs())
            elif path.startswith("/api/documents/") and path.endswith("/duplicates"):
                doc_id = int(path.split("/")[3])
                status, payload = self.app.duplicates_for(doc_id)
                self._send_json(status, payload)
            elif path.startswith("/api/documents/"):
                doc_id = int(path.split("/")[3])
                doc = self.app.get_doc(doc_id)
                self._send_json(200, doc) if doc else self._send_json(404, {"error": "Document not found."})
            elif path == "/api/search":
                self._send_json(200, self.app.search(qs.get("q", [""])[0]))
            elif path == "/api/export":
                fmt = qs.get("format", ["csv"])[0]
                status, ctype, filename, data = self.app.export(fmt)
                if status != 200:
                    self._send_json(status, json.loads(data))
                else:
                    self._send_text(200, ctype, data, filename)
            else:
                self._send_json(404, {"error": "Not found."})
        except ValueError:
            self._send_json(400, {"error": "That document ID is not a number."})
        except (FileNotFoundError, sqlite3.Error) as exc:
            self._send_json(500, {"error": f"Something went wrong on this computer: {exc}"})

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if path == "/api/upload":
                ctype = self.headers.get("Content-Type", "")
                if "multipart/form-data" not in ctype or "boundary=" not in ctype:
                    self._send_json(400, {"error": "Upload as a file (multipart form)."})
                    return
                boundary = ctype.split("boundary=")[1].strip().encode()
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    self._send_json(400, {"error": "Missing upload size."})
                    return
                if length > MAX_FILE_BYTES + 1024 * 1024:
                    self._send_json(413, {"error": "That file is over the 10 MB limit."})
                    return
                body = self.rfile.read(length)
                parsed_file = _parse_multipart(body, boundary)
                if not parsed_file:
                    self._send_json(400, {"error": "No file was attached. Choose a file first."})
                    return
                filename, data = parsed_file
                status, payload = self.app.upload(filename, data)
                self._send_json(status, payload)
            elif path == "/api/ask":
                body = self._read_json()
                if body is None:
                    self._send_json(400, {"error": "Send the question as JSON: {\"question\": \"…\"}."})
                    return
                self._send_json(200, self.app.ask(str(body.get("question", ""))))
            elif path == "/api/compare":
                body = self._read_json()
                if body is None:
                    self._send_json(400, {"error": "Send two document IDs as JSON: {\"a\": 1, \"b\": 2}."})
                    return
                try:
                    a_id, b_id = int(body.get("a")), int(body.get("b"))
                except (TypeError, ValueError):
                    self._send_json(400, {"error": "Pick two documents from the list."})
                    return
                status, payload = self.app.compare(a_id, b_id)
                self._send_json(status, payload)
            elif path == "/api/load-samples":
                status, payload = self.app.load_samples()
                self._send_json(status, payload)
            elif path == "/api/delete-all":
                body = self._read_json()
                if body is None:
                    self._send_json(400, {"error": "Send JSON: {\"confirm\": \"DELETE\"}."})
                    return
                status, payload = self.app.delete_all(str(body.get("confirm", "")))
                self._send_json(status, payload)
            else:
                self._send_json(404, {"error": "Not found."})
        except (sqlite3.Error, OSError) as exc:
            self._send_json(500, {"error": f"Something went wrong on this computer: {exc}"})

    def do_DELETE(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path.startswith("/api/documents/"):
            try:
                doc_id = int(path.split("/")[3])
            except ValueError:
                self._send_json(400, {"error": "That document ID is not a number."})
                return
            ok = self.app.delete_doc(doc_id)
            self._send_json(200 if ok else 404,
                            {"deleted": ok} if ok else {"error": "Document not found."})
        else:
            self._send_json(404, {"error": "Not found."})


def serve(host: str = "127.0.0.1", port: int = 8765, db_path: Path = DB_PATH):
    Handler.app = DocuMindApp(db_path)
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"DocuMind running at http://{host}:{port}  (local only, no external services)")
    print(f"Database: {db_path}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nDocuMind stopped.")
