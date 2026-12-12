"""End-to-end tests for DocuMind. Standard library unittest only.

Run:  python3 -m unittest discover -s tests -v
       (from the project root; no extra install needed)

Every test uses a temporary database and a real HTTP server on
127.0.0.1, and only the fictional sample documents in tests/samples/.
Nothing here calls an external service.
"""
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
import uuid
import zipfile
import zlib
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from documind.app import DocuMindApp, Handler  # noqa: E402
from documind import db as dbmod  # noqa: E402

SAMPLES = Path(__file__).parent / "samples"


def make_docx(text: str) -> bytes:
    xml = ('<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
           'wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>'
           + text + '</w:t></w:r></w:p></w:body></w:document>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", xml)
    return buf.getvalue()


def make_pdf(text: str) -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    comp = zlib.compress(stream)
    body = (b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
            b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
            b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R>>endobj\n"
            b"4 0 obj<</Length " + str(len(comp)).encode() + b"/Filter/FlateDecode>>stream\n"
            + comp + b"\nendstream endobj\ntrailer<</Root 1 0 R>>\n%%EOF")
    return body


class DocuMindTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db_path = Path(cls.tmp.name) / "test.db"
        Handler.app = DocuMindApp(cls.db_path)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.port = cls.server.server_address[1]
        import threading
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.tmp.cleanup()

    # -- helpers -------------------------------------------------------
    def request(self, method, path, body=None, headers=None):
        req = urllib.request.Request(self.base + path, data=body, method=method,
                                     headers=headers or {})
        try:
            with urllib.request.urlopen(req) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def get_json(self, path):
        status, body = self.request("GET", path)
        return status, json.loads(body)

    def post_json(self, path, payload):
        return self.request("POST", path, json.dumps(payload).encode(),
                            {"Content-Type": "application/json"})

    def upload(self, filename, data: bytes):
        boundary = uuid.uuid4().hex
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
                f"filename=\"{filename}\"\r\nContent-Type: application/octet-stream\r\n\r\n").encode()
        body += data + f"\r\n--{boundary}--\r\n".encode()
        return self.request("POST", "/api/upload", body,
                            {"Content-Type": f"multipart/form-data; boundary={boundary}"})

    def upload_sample(self, name):
        return self.upload(name, (SAMPLES / name).read_bytes())

    # -- tests ---------------------------------------------------------
    def test_01_health_and_empty_stats(self):
        status, data = self.get_json("/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        status, stats = self.get_json("/api/stats")
        self.assertEqual(stats["documents"], 0)

    def test_02_upload_and_parsing(self):
        status, body = self.upload_sample("invoice_acme_jan.txt")
        self.assertEqual(status, 201, body)
        data = json.loads(body)
        self.assertEqual(data["filename"], "invoice_acme_jan.txt")
        self.assertGreater(data["words"], 30)
        self.assertGreaterEqual(data["quality_score"], 50)
        self.doc_jan = data["id"]

    def test_03_exact_duplicate_rejected(self):
        status, body = self.upload_sample("invoice_acme_jan.txt")
        self.assertEqual(status, 409, body)
        self.assertIn("already", json.loads(body)["error"].lower())

    def test_04_upload_other_formats(self):
        for name, data in [
            ("contract_beta.txt", (SAMPLES / "contract_beta.txt").read_bytes()),
            ("expenses.csv", (SAMPLES / "expenses.csv").read_bytes()),
            ("note.docx", make_docx("Project note. The launch date is March 3, 2026. Budget is $4,000.00.")),
            ("memo.pdf", make_pdf("Quarterly memo. Revenue was $9,500.00 in January 2026.")),
        ]:
            status, body = self.upload(name, data)
            self.assertEqual(status, 201, f"{name}: {body}")

    def test_05_bronze_silver_gold_and_extraction(self):
        status, docs = self.get_json("/api/documents")
        jan = next(d for d in docs if d["filename"] == "invoice_acme_jan.txt")
        status, doc = self.get_json(f"/api/documents/{jan['id']}")
        self.assertEqual(status, 200)
        # Bronze keeps the raw text; Silver is the cleaned version.
        self.assertIn("Invoice INV-1042", doc["raw_text"])
        self.assertIn("Invoice INV-1042", doc["clean_text"])
        # Gold: extracted fields are literal substrings of the source.
        self.assertIn("$1,250.00", doc["fields"]["amounts"])
        self.assertIn("INV-1042", doc["fields"]["references"])
        self.assertIn("accounts@beta-retail.example", doc["fields"]["emails"])
        self.assertTrue(any("2026" in d for d in doc["fields"]["dates"]))
        # Quality: every check has a status and a plain-language detail.
        self.assertTrue(all(c["status"] in ("pass", "warn", "fail") for c in doc["quality"]))
        expected = round(100 * sum(1.0 if c["status"] == "pass" else 0.5 if c["status"] == "warn" else 0
                                   for c in doc["quality"]) / len(doc["quality"]))
        self.assertEqual(doc["quality_score"], expected, "quality score must match its stated formula")

    def test_06_search(self):
        status, data = self.get_json("/api/search?q=INV-1042")
        self.assertEqual(status, 200)
        self.assertEqual(len(data["results"]), 1)
        self.assertEqual(data["results"][0]["filename"], "invoice_acme_jan.txt")
        status, data = self.get_json("/api/search?q=nonexistentwordxyz")
        self.assertEqual(data["results"], [])

    def test_07_evidence_based_qa(self):
        status, body = self.post_json("/api/ask", {"question": "What is the total on invoice INV-1042?"})
        data = json.loads(body)
        self.assertEqual(status, 200)
        self.assertIsNotNone(data["answer"])
        self.assertIn("$1,250.00", data["answer"])
        self.assertTrue(data["evidence"])
        self.assertEqual(data["evidence"][0]["filename"], "invoice_acme_jan.txt")
        # Unknown question: must say so, not invent an answer.
        status, body = self.post_json("/api/ask", {"question": "What colour is the moon base?"})
        data = json.loads(body)
        self.assertIsNone(data["answer"])

    def test_08_compare_and_near_duplicates(self):
        status, docs = self.get_json("/api/documents")
        jan = next(d for d in docs if d["filename"] == "invoice_acme_jan.txt")
        feb_status, feb_body = self.upload_sample("invoice_acme_feb.txt")
        self.assertEqual(feb_status, 201, feb_body)
        feb = json.loads(feb_body)
        status, body = self.post_json("/api/compare", {"a": jan["id"], "b": feb["id"]})
        data = json.loads(body)
        self.assertEqual(status, 200)
        self.assertGreater(data["word_similarity_pct"], 50)
        self.assertIn("$1,250.00", data["amounts_only_in_a"])
        self.assertIn("$1,380.00", data["amounts_only_in_b"])
        self.assertTrue(data["shared_sentences"])
        status, dup = self.get_json(f"/api/documents/{jan['id']}/duplicates")
        self.assertTrue(any(d["filename"] == "invoice_acme_feb.txt" for d in dup["duplicates"]))

    def test_09_exports(self):
        for fmt, needle in [("csv", b"INV-1042"), ("json", b"INV-1042"), ("md", b"INV-1042")]:
            status, body = self.request("GET", f"/api/export?format={fmt}")
            self.assertEqual(status, 200, fmt)
            self.assertIn(needle, body)

    def test_10_rejected_inputs(self):
        status, body = self.upload("evil.exe", b"MZ fake")
        self.assertEqual(status, 400)
        status, body = self.upload("empty.txt", b"")
        self.assertEqual(status, 400)
        status, body = self.upload("../evil.txt", b"hello world, this is a test document.")
        self.assertEqual(status, 201, body)
        self.assertNotIn("..", json.loads(body)["filename"])
        status, body = self.post_json("/api/compare", {"a": 1, "b": 1})
        self.assertEqual(status, 400)

    def test_11_persistence_and_deletion(self):
        # Persistence: a fresh connection to the same file sees the rows.
        conn = dbmod.connect(self.db_path)
        self.assertGreater(len(dbmod.list_documents(conn)), 0)
        conn.close()
        status, docs = self.get_json("/api/documents")
        first = docs[0]
        status, _ = self.request("DELETE", f"/api/documents/{first['id']}")
        self.assertEqual(status, 200)
        status, docs = self.get_json("/api/documents")
        self.assertNotIn(first["id"], [d["id"] for d in docs])
        # Delete-all requires the exact word DELETE.
        status, body = self.post_json("/api/delete-all", {"confirm": "delete"})
        self.assertEqual(status, 400)
        status, body = self.post_json("/api/delete-all", {"confirm": "DELETE"})
        self.assertEqual(status, 200)
        self.assertGreater(json.loads(body)["deleted"], 0)
        status, stats = self.get_json("/api/stats")
        self.assertEqual(stats["documents"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
