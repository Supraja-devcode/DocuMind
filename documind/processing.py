"""Bronze / Silver / Gold processing, extraction, quality, search helpers.

All deterministic, local, and explainable. No model, no embeddings,
no external service. Every number shown in the UI comes from one of
the functions in this file, so a result can always be traced back to
the text it came from.

Bronze — the file exactly as uploaded (raw text, hash, size).
Silver — cleaned text: normalised whitespace, duplicate blank lines
         and repeated lines removed, plus fields pulled out by pattern.
Gold   — the validated, ready-to-use record: Silver fields + quality
         checks + search-ready sentences. Nothing is added that is
         not in the source text.
"""
from __future__ import annotations

import re
from collections import Counter

STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "if", "then", "else", "when",
    "at", "by", "for", "with", "about", "against", "between", "into",
    "through", "during", "before", "after", "above", "below", "to", "from",
    "up", "down", "in", "out", "on", "off", "over", "under", "again",
    "further", "once", "here", "there", "all", "any", "both", "each",
    "few", "more", "most", "other", "some", "such", "no", "nor", "not",
    "only", "own", "same", "so", "than", "too", "very", "can", "will",
    "just", "should", "now", "is", "are", "was", "were", "be", "been",
    "being", "have", "has", "had", "having", "do", "does", "did", "doing",
    "of", "this", "that", "these", "those", "i", "you", "he", "she", "it",
    "we", "they", "them", "his", "her", "its", "our", "their", "as", "am",
}

DATE_RE = re.compile(
    r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|"
    r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* \d{1,2}, \d{4})\b",
    re.I,
)
MONEY_RE = re.compile(r"(?:\$|£|€)\s?\d{1,3}(?:,\d{3})*(?:\.\d{2})?|\b\d+(?:\.\d{2})?\s?(?:USD|GBP|EUR)\b")
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_RE = re.compile(r"\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b")
PERCENT_RE = re.compile(r"\b\d+(?:\.\d+)?%")
# A reference must contain a digit, so the word "INVOICE" on its own is
# not mistaken for a reference number.
REF_RE = re.compile(r"\b(?:INV|PO|ORD|REF|CONTRACT|QUOTE)[- ]?[A-Z0-9]*\d[A-Z0-9-]*\b", re.I)
KV_RE = re.compile(r"^([A-Z][A-Za-z0-9 /&\-]{2,40}):\s+(.+)$", re.M)


def clean_text(raw: str) -> str:
    """Silver cleaning: normalise line endings and whitespace, drop
    blank lines and exact repeated lines (keeping first occurrence)."""
    lines = []
    seen: set[str] = set()
    for line in raw.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = re.sub(r"[ \t]+", " ", line).strip()
        if not line:
            continue
        if line in seen:
            continue
        seen.add(line)
        lines.append(line)
    return "\n".join(lines)


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'])", text.replace("\n", " "))
    return [p.strip() for p in parts if len(p.strip()) >= 10]


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def content_words(text: str) -> list[str]:
    return [w for w in words(text) if w not in STOPWORDS and len(w) > 2]


def shingles(text: str, n: int = 5) -> set[str]:
    toks = words(text)
    if len(toks) < n:
        return {" ".join(toks)} if toks else set()
    return {" ".join(toks[i:i + n]) for i in range(len(toks) - n + 1)}


def jaccard(a: set, b: set) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def extract_fields(text: str) -> dict:
    """Structured data pulled out by pattern only. Every value is a
    literal substring of the source text."""
    dates = sorted(set(DATE_RE.findall(text)))
    money_raw = MONEY_RE.findall(text)
    money = sorted(set(money_raw))
    emails = sorted(set(EMAIL_RE.findall(text)))
    phones = sorted(set(PHONE_RE.findall(text)))
    percents = sorted(set(PERCENT_RE.findall(text)))
    refs = sorted({r.upper() for r in REF_RE.findall(text)})
    key_values = []
    for m in KV_RE.finditer(text):
        label, value = m.group(1).strip(), m.group(2).strip()
        if len(value) <= 120:
            key_values.append({"label": label, "value": value})
    # De-duplicate key-values, keep first.
    seen = set()
    unique_kv = []
    for kv in key_values:
        if kv["label"].lower() not in seen:
            seen.add(kv["label"].lower())
            unique_kv.append(kv)
    return {
        "dates": dates,
        "amounts": money,
        "emails": emails,
        "phones": phones,
        "percentages": percents,
        "references": refs,
        "key_values": unique_kv[:30],
    }


def quality_checks(text: str, filename: str, fields: dict) -> list[dict]:
    """Plain-language checks. Status is pass / warn / fail.
    No check invents data — each one reports what was (not) found."""
    # One definition of "word" everywhere in DocuMind: whitespace-separated
    # tokens. (An earlier version used a regex count here, which disagreed
    # with the list and detail views — fixed during review.)
    word_count = len(text.split())
    checks = []

    def add(name: str, status: str, detail: str):
        checks.append({"name": name, "status": status, "detail": detail})

    if word_count == 0:
        add("Readable text", "fail", "No readable text was found in this file.")
    elif word_count < 20:
        add("Readable text", "warn", f"Only {word_count} words were found — very short for a document.")
    else:
        add("Readable text", "pass", f"{word_count} words found.")

    if not fields["dates"]:
        add("Dates", "warn", "No dates were found. Add a date if this document should have one.")
    else:
        add("Dates", "pass", f"{len(fields['dates'])} date(s) found: {', '.join(fields['dates'][:3])}.")

    if not fields["amounts"] and not fields["key_values"]:
        add("Numbers and labels", "warn", "No amounts or labelled fields (like “Total: …”) were found.")
    else:
        add("Numbers and labels", "pass",
            f"{len(fields['amounts'])} amount(s), {len(fields['key_values'])} labelled field(s).")

    lines = text.split("\n")
    dup_lines = len(lines) - len(set(lines))
    if dup_lines > max(5, len(lines) // 4):
        add("Repeated lines", "warn", f"{dup_lines} repeated lines were removed during cleaning.")
    else:
        add("Repeated lines", "pass", "No unusual repetition.")

    if "\ufffd" in text:
        add("Character encoding", "warn", "Some characters could not be decoded.")
    else:
        add("Character encoding", "pass", "Text decoded cleanly.")

    return checks


def quality_score(checks: list[dict]) -> int:
    """Integer 0–100 from the checks above: pass=full, warn=half, fail=0.
    The formula is shown in the UI next to the score."""
    if not checks:
        return 0
    total = sum(1.0 if c["status"] == "pass" else 0.5 if c["status"] == "warn" else 0.0
                for c in checks)
    return round(100 * total / len(checks))


def answer_question(question: str, docs: list[dict]) -> dict:
    """Extractive Q&A. Scores each sentence by shared content words
    with the question. Returns only sentences from the documents,
    with their source. When nothing matches well, says so plainly —
    it never writes an answer from nothing."""
    q_words = set(content_words(question))
    if not q_words:
        return {"answer": None, "evidence": [], "message": "Ask a question with a few specific words, for example “What is the total on invoice INV-1042?”"}
    scored = []
    for doc in docs:
        for i, sentence in enumerate(split_sentences(doc["clean_text"])):
            s_words = set(content_words(sentence))
            overlap = q_words & s_words
            if not overlap:
                continue
            # Overlap with the question, weighted by sentence coverage.
            score = len(overlap) / len(q_words) + 0.25 * (len(overlap) / max(len(s_words), 1))
            scored.append({"score": round(score, 3), "sentence": sentence,
                           "document_id": doc["id"], "filename": doc["filename"],
                           "sentence_no": i + 1})
    scored.sort(key=lambda s: -s["score"])
    top = scored[:3]
    if not top or top[0]["score"] < 0.35:
        return {"answer": None, "evidence": top,
                "message": "I could not find an answer in your documents. Try different words from the document itself, or upload the document that contains the answer."}
    return {"answer": top[0]["sentence"], "evidence": top,
            "message": "Answer taken word-for-word from your document — see the source below."}


def compare_docs(a: dict, b: dict) -> dict:
    """Compare two documents. All figures are computed from their text."""
    a_words, b_words = set(words(a["clean_text"])), set(words(b["clean_text"]))
    a_sent = set(split_sentences(a["clean_text"]))
    b_sent = set(split_sentences(b["clean_text"]))
    shared_sentences = sorted(a_sent & b_sent)
    only_a = sorted(a_sent - b_sent)
    only_b = sorted(b_sent - a_sent)
    fa, fb = extract_fields(a["clean_text"]), extract_fields(b["clean_text"])
    return {
        "doc_a": {"id": a["id"], "filename": a["filename"], "words": len(a["clean_text"].split())},
        "doc_b": {"id": b["id"], "filename": b["filename"], "words": len(b["clean_text"].split())},
        "word_similarity_pct": round(100 * jaccard(a_words, b_words), 1),
        "sentence_similarity_pct": round(100 * jaccard(a_sent, b_sent), 1),
        "shared_sentences": shared_sentences[:20],
        "only_in_a": only_a[:20],
        "only_in_b": only_b[:20],
        "shared_counts": {"shared_sentences": len(shared_sentences),
                          "only_in_a": len(only_a), "only_in_b": len(only_b)},
        "dates_only_in_a": sorted(set(fa["dates"]) - set(fb["dates"])),
        "dates_only_in_b": sorted(set(fb["dates"]) - set(fa["dates"])),
        "amounts_only_in_a": sorted(set(fa["amounts"]) - set(fb["amounts"])),
        "amounts_only_in_b": sorted(set(fb["amounts"]) - set(fa["amounts"])),
    }


def top_terms(text: str, n: int = 10) -> list[dict]:
    counts = Counter(content_words(text))
    return [{"term": term, "count": count} for term, count in counts.most_common(n)]
