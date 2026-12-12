# DocuMind

**Your documents, searchable on your own computer. Nothing is sent anywhere.**

DocuMind is a small, local document-intelligence tool for non-technical users.
Upload invoices, contracts, notes or expenses, then search them, ask questions
in plain English, compare two documents, and download a report — with every
answer quoted from the document it came from.

No paid APIs. No external AI service. No API keys, cloud accounts or Ollama.
Python standard library only.

![Architecture](docs/architecture.svg)

## What it does

| Task | How it works, in plain terms |
|---|---|
| **Upload & read** | .txt, .md, .csv, .json, .docx and text-based .pdf. Up to 10 MB each. |
| **Bronze / Silver / Gold** | Bronze = the file exactly as uploaded. Silver = cleaned text (blank and repeated lines removed). Gold = cleaned text + extracted fields + quality checks, stored in the local database. |
| **Find duplicates** | Exact duplicates are refused on upload (SHA-256). Near-duplicates are found by shared 5-word phrases, with a percentage. |
| **Search** | Full-text search (SQLite FTS5) with the matching passage highlighted. |
| **Ask a question** | Extractive answers only: the best-matching sentence from your documents, with its source. If no sentence matches well, it says so — it never invents an answer. |
| **Compare** | Two documents side by side: shared vs. unique sentences, word/sentence similarity, and dates/amounts that differ. |
| **Extract structured data** | Dates, amounts, emails, phones, percentages, reference numbers and `Label: value` fields — every value is a literal substring of the source text. |
| **Check quality** | Five plain-language checks (readable text, dates, numbers/labels, repeated lines, encoding). Score = pass full marks, warn half, fail 0, averaged. The formula is shown next to the score. |
| **Export** | CSV, JSON or a Markdown report of the extracted data. |
| **Delete** | Delete one document, or delete everything (type `DELETE` to confirm). Data lives only in `data/documind.db`, so deleting the rows deletes the data. |

## Install & run

Requirements: **Python 3.10+ only.** No `pip install` step.

```bash
cd documind
python3 run.py
# Open http://127.0.0.1:8765 in your browser
```

To use a different port: `python3 run.py --port 8000`

Stop with `Ctrl+C`. Your documents stay in `data/documind.db` and are
there again next time you start it.

## Try it in 60 seconds (demo script for hiring managers)

1. Open the app and click **Load sample documents** — 4 fictional files load:
   two Acme invoices, a Beta contract and an expenses list.
2. **Search** for `renewal` — one result, the contract, with the passage highlighted.
3. **Ask a question**: “What is the total on invoice INV-1042?”
   Answer, quoted: “The total on invoice INV-1042 is $1,250.00.”, from `invoice_acme_jan.txt`.
4. Ask something not in the documents (“What colour is the moon base?”) — it says it cannot find an answer, instead of guessing.
5. **Compare** the two invoices: 88.7% word similarity, 4 shared sentences, and the amounts that differ ($1,250.00 vs $1,380.00).
6. Open a document, click **Check for duplicates** — the February invoice is listed at 44.1% similar.
7. **Reports & data** → **Download CSV**, then **Delete all my data** (type `DELETE`).

## Project layout

```
documind/
  run.py                  Start the app (python3 run.py)
  requirements.txt        Intentionally empty — stdlib only
  documind/
    app.py                HTTP server, routes, validation, exports, deletion
    db.py                 SQLite schema, FTS5 search, persistence
    parsing.py            .txt/.md/.csv/.json/.docx/.pdf text extraction
    processing.py         Bronze/Silver/Gold, extraction, quality, Q&A, compare
  static/
    index.html  styles.css  app.js    The whole interface (no framework)
  tests/
    test_documind.py      11 end-to-end tests (unittest, stdlib only)
    samples/              4 fictional sample documents
  docs/
    architecture.svg      Architecture diagram
  ARCHITECTURE.md  TESTING.md  PRODUCTION_REVIEW.md
```

See [ARCHITECTURE.md](ARCHITECTURE.md) for the design and data flow, and
[TESTING.md](TESTING.md) for how to run the tests and what they cover.

## Design choices

- **One system font, one accent colour, no gradients, no animation.** The
  interface is meant to be read, not admired — consistent 8px spacing,
  tables instead of card walls, and every button does something.
- **No fake metrics.** The only numbers shown are real counts from the
  local database (documents, words, bytes) and scores computed by the
  formula shown next to them.
- **No invented answers.** Q&A is extractive: it returns sentences from
  your documents or says it does not know.
- **Local by default.** The server binds `127.0.0.1` only and makes no
  outbound network requests. There is no telemetry, no account, no key.

## Security & privacy

- File type allow-list (`.txt .md .csv .json .docx .pdf`), 10 MB limit,
  empty-file and unreadable-file errors in plain language.
- Filenames are sanitised; uploaded content is never written to disk
  under its original name, and path traversal (`../`) is stripped.
- JSON bodies are size-limited; upload and delete-all have explicit guards.
- No credentials, secrets or personal data in this repository. Sample
  documents use fictional companies and `.example` email addresses.
  Run `grep -rniE "api[_-]?key|password|AKIA" .` to verify — the only
  matches are the words “API keys” in documentation.

## Limitations — stated honestly

- **PDF is basic.** Text-based PDFs work; scanned-image PDFs do not
  (no OCR). The app says so when a PDF yields little text.
- **Q&A is keyword matching, not understanding.** It finds the sentence
  sharing the most content words with your question. Rephrase with words
  from the document if it misses.
- **Extraction is pattern-based.** Amounts need a currency symbol or code
  (`$1,250.00`, `48.50 USD`); bare numbers in a CSV are not treated as
  amounts. Dates must match common formats (2026-01-15, January 15, 2026).
- **Single user, local only.** No login, no multi-user access, no
  concurrent-edit handling beyond a database lock. Do not expose the port
  publicly — it is designed for `127.0.0.1`.
- **No OCR, no tables in PDFs, no .doc (old Word) or .xls support.**

See [PRODUCTION_REVIEW.md](PRODUCTION_REVIEW.md) for the full review:
what was verified, what was fixed, what remains, and what to build next.
