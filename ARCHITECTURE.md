# DocuMind architecture

![Architecture diagram](docs/architecture.svg)

## Data flow

```
Browser (index.html + app.js, no framework)
        │  fetch() — JSON / multipart upload
        ▼
ThreadingHTTPServer (127.0.0.1 only, stdlib http.server)
  └─ DocuMindApp  (documind/app.py)
        │  validates input, enforces limits, owns the lock
        ├─ parsing.extract_text()     .txt/.md/.csv/.json/.docx/.pdf
        ├─ processing.*               clean, extract, quality, Q&A, compare
        └─ db.*                       SQLite + FTS5
                ▼
        data/documind.db  (one file: documents table + documents_fts)
```

## Modules — what each one owns

| File | Owns | Does not own |
|---|---|---|
| `documind/app.py` | HTTP routes, request parsing, validation, error messages, exports, deletion, sample loading | Text extraction, scoring maths |
| `documind/db.py` | Schema, inserts, reads, deletes, FTS5 search, counts | Any HTTP or file-format logic |
| `documind/parsing.py` | One function per file type; returns text + warnings | Quality or search decisions |
| `documind/processing.py` | Cleaning, field extraction, quality checks + score, sentence scoring for Q&A, comparison, duplicate similarity | Storage or HTTP |
| `static/*` | Presentation only; every number comes from `/api/*` | Any calculation — none is done in the browser |

There is deliberately no service layer, no ORM, no plugin system and no
configuration file. For a single-user local tool those would be
unnecessary abstractions; the four modules above are the whole backend.

## Bronze / Silver / Gold

- **Bronze** — `raw_text`: the file exactly as extracted, stored unchanged.
  Also stored: filename, SHA-256, size, file type, upload time.
- **Silver** — `clean_text`: line endings normalised, whitespace collapsed,
  blank lines and exact repeated lines removed (first occurrence kept).
- **Gold** — `fields_json` + `quality_json` + `quality_score`: the Silver
  text plus pattern-extracted fields and the five quality checks.
  Gold is what search, Q&A, comparison and exports read.

## Search, Q&A, comparison — how the numbers are computed

- **Search:** SQLite FTS5 over `filename` + `clean_text`, ranked by BM25,
  with a 24-word snippet around the match. If FTS5 cannot parse the query,
  it falls back to `LIKE`. No embeddings, no external index.
- **Q&A:** content words (stopwords removed) from the question are matched
  against every sentence. Score = share of question words found + 0.25 ×
  share of sentence words matched. Top 3 sentences are returned as
  evidence; if the best score is below 0.35, the answer is `null` and the
  UI says no answer was found.
- **Comparison:** word-set and sentence-set Jaccard similarity, plus
  set differences for sentences, dates and amounts.
- **Duplicates:** exact = SHA-256; near = Jaccard similarity of 5-word
  shingles, listed at 30% and above.
- **Quality score:** `(pass×1 + warn×0.5 + fail×0) / number of checks × 100`,
  rounded to an integer. The formula is shown in the UI and asserted in
  the tests, so the score can never silently drift from its definition.

## Persistence & deletion

- One SQLite file, WAL mode, a single connection guarded by one lock
  (`check_same_thread=False` + `threading.Lock` — see the review for why).
- FTS5 is kept in sync by `AFTER INSERT` / `AFTER DELETE` triggers.
- Uploaded files are **not** kept on disk separately; only their text is
  stored in the database. Deleting a row therefore deletes the document.
  “Delete all” runs `DELETE FROM documents` (+ FTS table) after the user
  types `DELETE` exactly.

## Security model

Local-only by design. The threat model is: a user uploads their own
documents on their own computer. Protections in place are the allow-list,
size limit, filename sanitisation, JSON size limit, and no outbound
requests. There is no authentication because there is no remote access —
binding to `127.0.0.1` is the access control. Do not change the bind
address to `0.0.0.0` without adding authentication first.
