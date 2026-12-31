"""SQLite index plus a private copy of each file, so a result can open its page."""

import contextlib
import hashlib
import os
import sqlite3
import sys
from array import array
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from askdocs.extract import chunk_pages, read_pages, safe_name
from askdocs.search import Hit, Passage, search
from askdocs.semantic import Embedder, cosine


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


def _pack(vector: list[float]) -> bytes:
    return array("f", vector).tobytes()


def _unpack(blob: bytes) -> list[float]:
    vector = array("f")
    vector.frombytes(blob)
    return vector.tolist()


class Store:
    def __init__(self, root: Path, embedder: Embedder | None = None) -> None:
        self.embedder = embedder  # when set, new documents also get meaning vectors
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
                CREATE TABLE IF NOT EXISTS vectors(
                    chunk_id INTEGER PRIMARY KEY REFERENCES chunks(id) ON DELETE CASCADE,
                    model TEXT NOT NULL, vec BLOB NOT NULL);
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
        chunks = chunk_pages(pages)
        vectors = self.embedder.embed(["\n".join(sents) for _, sents in chunks]) if self.embedder else []
        with self._db() as db:
            if old:
                db.execute("DELETE FROM docs WHERE id = ?", (old[0],))
            cursor = db.execute(
                "INSERT INTO docs(name, hash, pages, empty_pages) VALUES (?, ?, ?, ?)",
                (name, digest, len(pages), empty),
            )
            assert cursor.lastrowid is not None
            doc = Document(cursor.lastrowid, name, len(pages), empty)
            for n, (page, sents) in enumerate(chunks):
                chunk = db.execute(
                    "INSERT INTO chunks(doc_id, page, text) VALUES (?, ?, ?)", (doc.id, page, "\n".join(sents))
                )
                if self.embedder:
                    db.execute(
                        "INSERT INTO vectors(chunk_id, model, vec) VALUES (?, ?, ?)",
                        (chunk.lastrowid, self.embedder.model_id, _pack(vectors[n])),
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

    def vectors(self, model: str) -> list[list[float]] | None:
        """One vector per passage, in the order of `passages()`; None unless every passage has one."""
        with self._db() as db:
            rows = db.execute(
                "SELECT v.vec FROM chunks c JOIN docs d ON d.id = c.doc_id "
                "LEFT JOIN vectors v ON v.chunk_id = c.id AND v.model = ? ORDER BY d.name, c.id",
                (model,),
            ).fetchall()
        if not rows or any(blob is None for (blob,) in rows):
            return None
        return [_unpack(blob) for (blob,) in rows]

    def build_vectors(self, say: Callable[[str], None] = print) -> int:
        """Give every passage a vector from the current model; returns how many were built.
        Old vectors from another model are dropped, so a changed model rebuilds everything."""
        assert self.embedder
        model = self.embedder.model_id
        with self._db() as db:
            db.execute("DELETE FROM vectors WHERE model != ?", (model,))
            rows = db.execute(
                "SELECT c.id, c.text FROM chunks c LEFT JOIN vectors v ON v.chunk_id = c.id "
                "WHERE v.chunk_id IS NULL"
            ).fetchall()
        if rows:
            say(f"building vectors for {len(rows)} passages ...")
            vectors = self.embedder.embed([text for _, text in rows])
            with self._db() as db:
                db.executemany(
                    "INSERT OR REPLACE INTO vectors(chunk_id, model, vec) VALUES (?, ?, ?)",
                    [(cid, model, _pack(v)) for (cid, _), v in zip(rows, vectors)],
                )
        return len(rows)

    def find(self, question: str, limit: int = 3, words_only: bool = False) -> tuple[list[Hit], str]:
        """Search. The second value says how: 'words and meaning' or 'words only'."""
        passages = self.passages()
        vectors = None if words_only or not self.embedder else self.vectors(self.embedder.model_id)
        if self.embedder is None or vectors is None:
            return search(passages, question, limit), "words only"
        similarity = cosine(self.embedder.embed([question])[0], vectors)
        return search(passages, question, limit, similarity), "words and meaning"
