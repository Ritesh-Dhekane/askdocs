"""Turn a file into a list of page texts, and pages into sentence-aware chunks."""

import io
import re
from pathlib import PurePosixPath

from pypdf import PdfReader

MAX_BYTES = 25 * 1024 * 1024
MAX_PAGES = 2000
MAX_CHARS = 5_000_000
EXTENSIONS = (".pdf", ".txt", ".md")


class DocumentError(Exception):
    """A file that cannot be indexed; the message is meant for the user."""


def safe_name(name: str) -> str:
    """Display name only: no directories, control characters or unbounded length."""
    base = PurePosixPath(name.replace("\\", "/")).name
    base = "".join(c for c in base if c.isprintable()).strip().lstrip(".")
    if len(base) > 120:
        suffix = PurePosixPath(base).suffix[:10]
        base = base[: 120 - len(suffix)] + suffix
    if not base:
        raise DocumentError("The file has no usable name.")
    return base


def read_pages(name: str, data: bytes) -> list[str]:
    ext = PurePosixPath(name).suffix.lower()
    if ext not in EXTENSIONS:
        raise DocumentError(f"{name}: only {', '.join(EXTENSIONS)} files are supported.")
    if len(data) > MAX_BYTES:
        raise DocumentError(f"{name}: larger than the {MAX_BYTES // 1024 // 1024} MB limit.")
    if ext == ".pdf":
        pages = _read_pdf(name, data)
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise DocumentError(f"{name}: not UTF-8 text.") from None
        pages = text.split("\f")
    if len(pages) > MAX_PAGES:
        raise DocumentError(f"{name}: more than {MAX_PAGES} pages.")
    if sum(map(len, pages)) > MAX_CHARS:
        raise DocumentError(f"{name}: more text than the {MAX_CHARS:,} character limit.")
    if not any(re.search(r"\w", p) for p in pages):
        hint = " It looks scanned (images only); run OCR on it first." if ext == ".pdf" else ""
        raise DocumentError(f"{name}: no text found.{hint}")
    return pages


def _read_pdf(name: str, data: bytes) -> list[str]:
    locked = f"{name}: the PDF is password protected. Save an unlocked copy and add that."
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                opened = reader.decrypt("")
            except Exception:  # e.g. AES without the optional crypto library
                raise DocumentError(locked) from None
            if not opened:
                raise DocumentError(locked)
        if len(reader.pages) > MAX_PAGES:
            raise DocumentError(f"{name}: more than {MAX_PAGES} pages.")
        pages: list[str] = []
        total = 0
        for page in reader.pages:
            text = page.extract_text() or ""
            total += len(text)
            if total > MAX_CHARS:
                raise DocumentError(f"{name}: more text than the {MAX_CHARS:,} character limit.")
            pages.append(text)
        return pages
    except DocumentError:
        raise
    except Exception:  # pypdf raises many unrelated types on damaged input
        raise DocumentError(f"{name}: could not read this PDF; it may be damaged.") from None


_ABBREVIATION = re.compile(r"(?:\b(?:Mr|Mrs|Ms|Dr|Prof|St|No|Fig|Sec|vs|etc|approx|e\.g|i\.e)|\b[A-Z])\.$")


def _blocks(text: str) -> list[str]:
    """Join wrapped lines; break at blank lines, bullets and short heading-like lines."""
    lines = [line.strip() for line in text.splitlines()]
    width = max(map(len, lines), default=0)
    blocks = [""]
    for i, line in enumerate(lines):
        following = lines[i + 1] if i + 1 < len(lines) else ""
        if not line:
            blocks.append("")
            continue
        if re.match(r"(?:[-*•#]|\d+[.)])\s", line):
            blocks.append("")
        blocks[-1] += line[:-1] if re.search(r"[a-z]-$", line) else line + " "
        if line.startswith("#") or (len(line) < width * 0.6 and following[:1].isupper()):
            blocks.append("")
    return [" ".join(b.split()) for b in blocks if b.strip()]


def sentences(text: str, max_words: int = 60) -> list[str]:
    out: list[str] = []
    for block in _blocks(text):
        parts: list[str] = []
        for piece in re.split(r"(?<=[.!?])\s+(?=[\"'(\[]?[A-Z0-9])", block):
            if parts and _ABBREVIATION.search(parts[-1]):
                parts[-1] += " " + piece
            else:
                parts.append(piece)
        for part in parts:
            words = part.split()  # tables and lists can have no punctuation at all
            out += [" ".join(words[i : i + max_words]) for i in range(0, len(words), max_words)]
    return out


def chunk_pages(pages: list[str], size: int = 3, max_words: int = 90) -> list[tuple[int, list[str]]]:
    """(page number, sentences). A chunk never crosses a page; neighbours share one sentence."""
    chunks: list[tuple[int, list[str]]] = []
    for number, text in enumerate(pages, 1):
        sents = sentences(text)
        start = 0
        while start < len(sents):
            end = start + 1
            words = len(sents[start].split())
            while end < len(sents) and end - start < size and words + len(sents[end].split()) <= max_words:
                words += len(sents[end].split())
                end += 1
            chunks.append((number, sents[start:end]))
            if end >= len(sents):
                break
            start = end - 1 if end - start > 1 else end
    return chunks
