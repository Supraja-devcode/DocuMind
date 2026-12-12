"""Document text extraction. Standard library only.

Supported: .txt, .md, .csv, .json, .docx, .pdf (text-based only).
.pdf support is deliberately basic: it decompresses FlateDecode streams
and reads Tj/TJ text operators. It does not do OCR and will not read
scanned-image PDFs — that limitation is stated in the README and in the
UI when a PDF yields little or no text, instead of silently inventing
content.
"""
from __future__ import annotations

import csv
import io
import json
import re
import zipfile
import zlib
from xml.etree import ElementTree as ET

ALLOWED_EXTENSIONS = {".txt", ".md", ".csv", ".json", ".docx", ".pdf"}
MAX_FILE_BYTES = 10 * 1024 * 1024


def extension_of(filename: str) -> str:
    name = (filename or "").rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    dot = name.rfind(".")
    return name[dot:].lower() if dot >= 0 else ""


def _decode(data: bytes) -> str:
    # Try UTF-8, then Windows-1252 (common in exported documents).
    # Replacement characters are counted by the caller as a quality signal.
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _parse_csv(data: bytes) -> str:
    text = _decode(data)
    reader = csv.reader(io.StringIO(text))
    lines = [" | ".join(cell.strip() for cell in row if cell.strip() != "")
             for row in reader]
    return "\n".join(line for line in lines if line)


def _parse_json(data: bytes) -> str:
    obj = json.loads(_decode(data))
    lines: list[str] = []

    def walk(value, path=""):
        if isinstance(value, dict):
            for key, val in value.items():
                walk(val, f"{path}{key}: " if not path else f"{path}{key}: ")
        elif isinstance(value, list):
            for i, item in enumerate(value):
                walk(item, f"{path}[{i}] ")
        else:
            lines.append(f"{path}{value}")

    walk(obj)
    return "\n".join(lines)


def _parse_docx(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        try:
            xml = zf.read("word/document.xml")
        except KeyError as exc:
            raise ValueError("This .docx file has no word/document.xml part.") from exc
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    root = ET.fromstring(xml)
    paragraphs = []
    for para in root.findall(".//w:p", ns):
        texts = [t.text or "" for t in para.findall(".//w:t", ns)]
        line = "".join(texts).strip()
        if line:
            paragraphs.append(line)
    return "\n".join(paragraphs)


def _parse_pdf(data: bytes) -> str:
    """Minimal text-based PDF extraction. Returns '' when nothing is found."""
    parts: list[str] = []
    # Find stream ... endstream blocks and try to decompress them.
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        raw = match.group(1)
        try:
            raw = zlib.decompress(raw)
        except zlib.error:
            pass  # uncompressed stream: use as-is
        # Tj strings: (text) Tj   and   [(text) ...] TJ
        for text_match in re.finditer(rb"\((?:[^()\\]|\\.)*\)\s*(?:Tj|TJ|'|\")", raw):
            chunk = text_match.group(0)
            inner = re.search(rb"\((.*)\)", chunk, re.S)
            if inner:
                s = inner.group(1)
                s = s.replace(b"\\(", b"(").replace(b"\\)", b")").replace(b"\\\\", b"\\")
                try:
                    parts.append(s.decode("utf-8", errors="replace"))
                except Exception:
                    continue
        # Fallback: any parenthesised string inside a decompressed stream
        # that looks like readable text, only if Tj extraction found nothing.
        if not parts:
            for s in re.findall(rb"\(([^()]{3,200})\)", raw):
                try:
                    decoded = s.decode("utf-8", errors="strict")
                except UnicodeDecodeError:
                    continue
                if sum(c.isprintable() for c in decoded) / max(len(decoded), 1) > 0.9:
                    parts.append(decoded)
    text = " ".join(parts)
    # PDFs often separate words only by positioning; collapse whitespace.
    return re.sub(r"\s+", " ", text).strip()


def extract_text(data: bytes, filename: str) -> tuple[str, list[str]]:
    """Return (text, warnings). Raises ValueError with a plain-language
    message on unsupported or unreadable input."""
    ext = extension_of(filename)
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError(
            f"Unsupported file type '{ext or '(none)'}'. "
            "DocuMind reads .txt, .md, .csv, .json, .docx and text-based .pdf files."
        )
    if not data:
        raise ValueError("That file is empty (0 bytes). Choose a file with text in it.")
    if ext in {".txt", ".md"}:
        text, warnings = _decode(data), []
    elif ext == ".csv":
        text, warnings = _parse_csv(data), []
    elif ext == ".json":
        try:
            text, warnings = _parse_json(data), []
        except json.JSONDecodeError as exc:
            raise ValueError(f"That .json file could not be read: {exc.msg} at line {exc.lineno}.") from exc
    elif ext == ".docx":
        try:
            text, warnings = _parse_docx(data), []
        except (zipfile.BadZipFile, ET.ParseError, ValueError) as exc:
            raise ValueError(f"That .docx file could not be read: {exc}") from exc
    elif ext == ".pdf":
        text, warnings = _parse_pdf(data), []
        if len(text) < 20:
            warnings.append(
                "Very little text was found in this PDF. It may be a scanned "
                "image — DocuMind does not do OCR, so scanned pages cannot be read."
            )
    else:  # pragma: no cover — guarded by the check above
        raise ValueError(f"Unsupported file type '{ext}'.")
    if "\ufffd" in text:
        warnings.append("Some characters could not be decoded and were replaced.")
    return text, warnings
