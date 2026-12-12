# DocuMind — production-readiness review

**Date:** 11 December 2026 · **Reviewer role:** independent principal
engineer / product designer / QA (as requested) · **Version reviewed:** 1.0.0

## Important correction to the brief

No existing DocuMind application was found to review. I searched the
workspace (`find ~ -iname "*docu*"`), the goals folders and memory — the
only matches were unrelated document icons and files. There was no
repository, no frontend, no backend and no prior test results to audit.

So this review is honest about what happened instead: **DocuMind was
built from scratch in this session, and then reviewed against the brief
as it was built.** Nothing below is presented as a review of a prior
codebase, and no test result is claimed for work that did not run.

## What was built

A local, dependency-free document-intelligence app in
`~/workspace/documind/` — Python 3.12 standard library only
(`http.server`, `sqlite3` with FTS5, `hashlib`, `re`, `csv`, `json`,
`zipfile`), one system font, one accent colour, no framework, no
gradients, no animation. 1,630 lines total across backend, frontend
and tests. Full layout in `README.md`.

## Verified functionality — actual results, not claims

Automated tests: **11 tests, 11 passed, ~0.6 s** (`python3 -m unittest
discover -s tests -v`, Python 3.12.3, run 11 Dec 2026). Manual `curl`
checks against a live server on the same day confirmed the same
workflows end-to-end. Results:

| Workflow | Result (measured) |
|---|---|
| Upload & parsing | .txt, .csv, .docx and .pdf (FlateDecode, built in-test) all upload with 201. Jan invoice: 81 words, quality 100/100. |
| Duplicate detection | Exact re-upload → 409 “already in DocuMind”. Near-duplicate: Feb invoice listed at 44.1% (5-word shingle Jaccard). |
| Search | `renewal` → 1 result, `contract_beta.txt`, highlighted snippet. Nonsense word → 0 results. |
| Evidence-based Q&A | “What is the total on invoice INV-1042?” → “The total on invoice INV-1042 is $1,250.00.”, score 1.0, source sentence 2 of `invoice_acme_jan.txt`. Unanswerable question → answer `null`, plain-language message, no invented answer. |
| Document comparison | Jan vs Feb invoices: 88.7% word similarity, 33.3% sentence similarity, 4 shared / 4+4 unique sentences, amounts-only-in-each $1,250.00 / $1,380.00, dates-only-in-each correct. |
| Structured extraction | Jan invoice: dates Jan 12 & 15 2026, amount $1,250.00, email `accounts@beta-retail.example`, reference `INV-1042`, 4 labelled fields. Contract: `CONTRACT-2026-014`, $950.00. |
| Data quality validation | 5 checks per document; score formula asserted in tests. Expenses CSV scores 90/100 (one warn: no amounts/labels, because its amounts have no currency symbol). |
| Bronze / Silver / Gold | Raw text stored unchanged; cleaned text has blank/repeated lines removed; Gold = cleaned text + fields + quality, stored in SQLite. |
| Database persistence | Server restarted with 4 documents loaded → stats still 4 documents, 1,982 bytes, 314 words. A second connection to the same file sees the same rows. |
| Report exports | CSV, JSON and Markdown all return 200 and contain `INV-1042`; CSV has 4 rows with correct dates/amounts/references. |
| Local data deletion | Single delete → 200, document gone. Delete-all with `delete` (lowercase) → 400, nothing deleted. With `DELETE` → 4 deleted, stats 0/0/0. |
| No paid services | No imports beyond the standard library; no network calls in code; `requirements.txt` is intentionally empty; server binds `127.0.0.1` only. Verified by code inspection and by the test run (no external access). |
| Frontend | `index.html`, `styles.css`, `app.js` all return 200; `node --check` on `app.js` and `py_compile` on all Python files pass. |

## Bugs found during the review — and fixed

These were real failures found by running the tests, not style notes:

1. **SQLite thread error (all uploads returned 500).** The database
   connection was created in the main thread and used by HTTP handler
   threads. First test run: 8 failures, 3 errors. Fixed with
   `check_same_thread=False` plus the existing single `threading.Lock`
   (documented in `db.py` and `ARCHITECTURE.md`). Re-run: 11/11 pass.
2. **Word counts disagreed (69 / 81 / 88 for the same invoice).**
   The list view used a SQL space-count, the detail view used
   whitespace tokens, and the quality check used a regex token count.
   Fixed to one definition everywhere — whitespace-separated tokens —
   and the total now reconciles: 81 + 83 + 41 + 109 = 314 words in stats.
3. **Reference extraction false positive.** The word “INVOICE” was
   extracted as a reference (`INV` + `OICE`). Fixed: a reference must
   contain a digit. `INV-1042` still matches; the contract reference
   is now the full `CONTRACT-2026-014` instead of the truncated
   `CONTRACT-2026`.
4. **`.gitignore` negation** for `data/.gitkeep` did not work as written;
   corrected to `data/*` + `!data/.gitkeep`.

## Design review — what was changed from generic patterns

- No gradients, no animations, no card walls: tables and plain sections,
  one system font, one accent (`#0f766e`), 8px spacing scale.
- No fake metrics: the only numbers are real database counts and scores
  whose formula is shown next to them.
- No placeholder buttons: every button in the UI is wired to a working
  endpoint (upload, samples, duplicates, delete, search, ask, compare,
  three exports, delete-all). There is no “Learn more” or dead link.
- Copy is plain and specific: errors say what happened and what to do
  (“That file is over the 10 MB limit…”, “Scanned-image PDFs cannot be
  read — DocuMind does not do OCR”), instead of generic “Something went wrong”.
- No unnecessary abstractions: four backend modules, no service layer,
  no ORM, no config file, no plugin system.

## Repository sweep

- **Personal data:** none. Samples use fictional companies (Acme Supplies
  Ltd, Beta Retail Group), fictional people, and `.example` email addresses.
  A grep for the user's name, city and real email domains in the samples
  found nothing.
- **Credentials:** none. A grep for `api[_-]?key|password|AKIA|BEGIN … PRIVATE`
  found only the words “tokens” (word-count comment) and “API keys” (in
  documentation stating that none are needed).
- **Unnecessary files:** `__pycache__` / `*.pyc` and the test database
  were removed before delivery; `data/` is git-ignored except `.gitkeep`.
  `requirements.txt` is deliberately empty and says so.

## Remaining limitations (honest)

- **PDF is basic.** Text-based PDFs work; scanned-image PDFs do not (no
  OCR). The app warns when a PDF yields little text, but it cannot read
  tables or multi-column PDF layouts reliably.
- **Q&A is keyword matching, not understanding.** It scores sentences by
  shared content words (threshold 0.35). Paraphrased questions that share
  no words with the document will miss; the fix is to rephrase with words
  from the document. It will not do arithmetic, summarise, or answer
  across documents in one sentence.
- **Extraction is pattern-based.** Amounts need a currency symbol/code;
  bare numbers in a CSV are not amounts. Dates must be in common formats.
  No named-entity recognition, no table extraction from PDFs.
- **Single user, local only.** No login, no multi-user access. Binding to
  `127.0.0.1` is the access control — do not expose the port publicly
  without adding authentication.
- **Scale is untested beyond the samples.** The design (SQLite + FTS5,
  one lock) is intended for personal collections, not thousands of large
  documents; no load test was run and none is claimed.
- **No automated UI test.** The frontend was verified by loading its
  files (200s), `node --check`, and the API it calls; no browser-driven
  click-through test was run.

## Recommended future enhancements

1. **OCR (optional, still local):** bundle Tesseract as an opt-in extra
   for scanned PDFs, clearly labelled as the one non-stdlib dependency.
2. **Better Q&A:** stemming + synonym handling, and multi-sentence answers
   when a question spans two sentences.
3. **Table extraction:** proper CSV-style tables from .docx and simple PDFs.
4. **Browser UI test:** a small Playwright script driving upload → search →
   ask → compare → export → delete, so the frontend is tested the way a
   user uses it.
5. **Packaging:** a one-file executable / desktop wrapper so a hiring
   manager can run it without a terminal (`./run.sh` is the current
   one-step start).
6. **Per-document notes / tags:** a small, user-facing way to label
   documents without changing the extraction rules.

## How to demonstrate it

See the 60-second demo script in `README.md` (load samples → search
`renewal` → ask about INV-1042 → ask an unanswerable question → compare
the invoices → download CSV → delete all). The strongest talking points
for a hiring manager are the honest failure modes: it says “I could not
find an answer” instead of guessing, it refuses exact duplicates, and
its quality score is a stated formula, not a black box.
