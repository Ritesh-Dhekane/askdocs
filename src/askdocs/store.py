"""SQLite index plus a private copy of each file, so a result can open its page."""

import contextlib
import hashlib
import os
import sqlite3
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from askdocs.extract import chunk_pages, read_pages, safe_name
from askdocs.search import Passage


def default_data_dir() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = str(Path.home() / "Library" / "Application Support")
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "askdocs"


@dataclass
class Document:
    id: int
    name: str
    pages: int
    empty_pages: int


class Store:
    def __init__(self, root: Path) -> None:
        self.files = root / "files"
        self.files.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.database = root / "index.db"
        with self._db() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS docs(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL,
                    hash TEXT NOT NULL, pages INTEGER NOT NULL, empty_pages INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS chunks(
                    id INTEGER PRIMARY KEY, page INTEGER NOT NULL, text TEXT NOT NULL,
                    doc_id INTEGER NOT NULL REFERENCES docs(id) ON DELETE CASCADE);
                """
            )

    @contextlib.contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.database, timeout=30)
        try:
            db.execute("PRAGMA foreign_keys = ON")
            with db:  # one transaction
                yield db
        finally:
            db.close()

    def path(self, doc: Document) -> Path:
        return self.files / f"{doc.id}{Path(doc.name).suffix.lower()}"

    def documents(self) -> list[Document]:
        with self._db() as db:
            rows = db.execute("SELECT id, name, pages, empty_pages FROM docs ORDER BY name")
            return [Document(*row) for row in rows]

    def get(self, doc_id: int) -> Document | None:
        return next((d for d in self.documents() if d.id == doc_id), None)

    def add(self, name: str, data: bytes) -> tuple[Document, str]:
        """Index a file. A changed file with a known name replaces the old version."""
        name = safe_name(name)
        digest = hashlib.sha256(data).hexdigest()
        with self._db() as db:
            old = db.execute("SELECT id, hash FROM docs WHERE name = ?", (name,)).fetchone()
        if old and old[1] == digest and (doc := self.get(old[0])) and self.path(doc).exists():
            return doc, "unchanged"
        pages = read_pages(name, data)  # raises before the old version is touched
        empty = sum(not p.strip() for p in pages)
        with self._db() as db:
            if old:
                db.execute("DELETE FROM docs WHERE id = ?", (old[0],))
            cursor = db.execute(
                "INSERT INTO docs(name, hash, pages, empty_pages) VALUES (?, ?, ?, ?)",
                (name, digest, len(pages), empty),
            )
            assert cursor.lastrowid is not None
            doc = Document(cursor.lastrowid, name, len(pages), empty)
            db.executemany(
                "INSERT INTO chunks(doc_id, page, text) VALUES (?, ?, ?)",
                [(doc.id, page, "\n".join(sents)) for page, sents in chunk_pages(pages)],
            )
            self.path(doc).write_bytes(data)
        if old:
            (self.files / f"{old[0]}{Path(name).suffix.lower()}").unlink(missing_ok=True)
        return doc, "replaced" if old else "added"

    def remove(self, doc: Document) -> None:
        with self._db() as db:
            db.execute("DELETE FROM docs WHERE id = ?", (doc.id,))
        self.path(doc).unlink(missing_ok=True)

    def passages(self) -> list[Passage]:
        with self._db() as db:
            rows = db.execute(
                "SELECT d.id, d.name, c.page, c.text FROM chunks c JOIN docs d ON d.id = c.doc_id "
                "ORDER BY d.name, c.id"
            )
            return [Passage(i, name, page, text.split("\n")) for i, name, page, text in rows]
