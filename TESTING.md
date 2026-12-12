# Testing DocuMind

No extra install. Python 3.10+ standard library only.

## Run the tests

```bash
cd documind
python3 -m unittest discover -s tests -v
```

Expected result (verified 2026-12-11, Python 3.12.3):

```
Ran 11 tests in ~0.6s
OK
```

The tests start a real HTTP server on `127.0.0.1` with a temporary
database, upload the fictional samples in `tests/samples/`, and exercise
the API over HTTP — they do not call internal functions directly, except
for the persistence check, which opens a second connection to the same
database file.

## What the 11 tests cover

| Test | Verifies |
|---|---|
| `test_01` | Health endpoint; empty database reports 0 documents |
| `test_02` | Upload + parsing of a text invoice; words and quality score present |
| `test_03` | Exact duplicate upload is refused with 409 |
| `test_04` | Other formats upload: .txt, .csv, .docx (built in-test), .pdf (built in-test, FlateDecode) |
| `test_05` | Bronze/Silver/Gold: raw vs cleaned text, extracted fields are literal substrings, quality score matches its stated formula |
| `test_06` | Search finds `INV-1042` in exactly 1 document; a nonsense word finds none |
| `test_07` | Q&A returns “The total on invoice INV-1042 is $1,250.00.” with evidence; an unanswerable question returns no answer |
| `test_08` | Compare: Jan vs Feb invoices — word similarity > 50%, amounts differ ($1,250.00 vs $1,380.00); near-duplicate listed |
| `test_09` | Exports: CSV, JSON and Markdown all contain `INV-1042` |
| `test_10` | Rejected inputs: `.exe` (400), empty file (400), `../evil.txt` filename sanitised, comparing a document with itself (400) |
| `test_11` | Persistence (fresh connection sees the rows), single delete, delete-all guard (wrong confirmation refused), delete-all empties the database |

## Manual checks performed (2026-12-11)

In addition to the automated tests, the running app was checked with
`curl` against a live server:

- `POST /api/load-samples` → loaded 4 documents; stats: 4 documents,
  1,982 bytes, 314 words (81 + 83 + 41 + 109 — counts now agree across
  list, detail, quality and stats views; see PRODUCTION_REVIEW.md).
- Search `renewal` → 1 result, `contract_beta.txt`, highlighted snippet.
- Ask “What is the total on invoice INV-1042?” → quoted answer, score 1.0,
  source `invoice_acme_jan.txt` sentence 2.
- Ask an unanswerable question → answer `null` with a plain-language message.
- Compare Jan vs Feb invoices → 88.7% word similarity, 33.3% sentence
  similarity, 4 shared sentences, amounts-only-in-each correct.
- Duplicates for Jan invoice → Feb invoice at 44.1%.
- Export CSV → 4 rows, correct dates/amounts/references.
- Restart server → 4 documents still present (persistence).
- Delete-all with wrong confirmation → 400, nothing deleted; with
  `DELETE` → 4 deleted, stats 0.
- `node --check static/app.js` and `python3 -m py_compile` on all
  Python files pass; `index.html`, `styles.css`, `app.js` all return 200.

## Adding a test

Add a `test_NN_...` method to `tests/test_documind.py`. Tests run
alphabetically, so number new tests after the existing ones and do not
rely on state from a later test. Use only the fictional samples or
documents built inside the test (see `make_docx` / `make_pdf`).
