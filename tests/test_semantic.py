"""Meaning search: fusion and refusal logic, vector storage, download checks, and the real model."""

import hashlib
import io
import os
import socket
import sqlite3
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from make_samples import make_pdf

from askdocs import semantic
from askdocs.search import Passage, search
from askdocs.semantic import ModelError
from askdocs.store import Store


class FakeEmbedder:
    """Two 'meanings': time off, or anything else. Enough to test the plumbing without the model."""

    model_id = "fake@1"

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        leave = ("leave", "vacation", "holiday")
        return [[1.0, 0.0] if any(w in t.lower() for w in leave) else [0.0, 1.0] for t in texts]


LEAVE = Passage(1, "hr.pdf", 2, ["Employees receive 24 days of annual leave."])
OTHER = Passage(1, "hr.pdf", 3, ["The office has a kettle and a toaster."])


def test_meaning_finds_a_page_that_shares_no_words() -> None:
    passages = [OTHER, LEAVE]
    assert search(passages, "How many vacation days do I get?") == []
    hits = search(passages, "How many vacation days do I get?", similarity=[0.1, 0.8])
    assert [h.passage.page for h in hits] == [2]
    assert hits[0].highlight == {0}  # no shared words, so the whole passage is shown


def test_close_meaning_alone_below_the_threshold_is_still_refused() -> None:
    assert search([OTHER, LEAVE], "How many vacation days do I get?", similarity=[0.1, 0.3]) == []


def test_fusion_orders_by_both_rankings() -> None:
    a = Passage(1, "a", 1, ["The deposit is paid once."])
    b = Passage(1, "a", 2, ["The deposit is paid once, and the deposit is refundable."])
    c = Passage(1, "a", 3, ["Money held by the owner."])
    # Words rank a and b (c has no shared word). Meaning ranks c, b, a.
    # c scores 1/61 from one list; a and b each score about 1/61 + 1/63 from two.
    # Being in both lists beats being first in only one.
    hits = search([a, b, c], "deposit paid", similarity=[0.55, 0.6, 0.9])
    assert {h.passage.page for h in hits[:2]} == {1, 2}
    assert hits[2].passage.page == 3


def test_words_still_count_when_meaning_is_far() -> None:
    hits = search([LEAVE, OTHER], "annual leave", similarity=[0.0, 0.0])
    assert [h.passage.page for h in hits] == [2]


@pytest.fixture
def fake_store(tmp_path: Path) -> Store:
    return Store(tmp_path / "data", FakeEmbedder())  # type: ignore[arg-type]


PDF = make_pdf([["Staff receive 24 days of annual leave."], ["There is a kettle in the kitchen."]])


def test_vectors_are_stored_with_the_index(fake_store: Store) -> None:
    fake_store.add("hr.pdf", PDF)
    assert fake_store.vectors("fake@1") == [[1.0, 0.0], [0.0, 1.0]]
    hits, mode = fake_store.find("vacation days?")
    assert mode == "words and meaning"
    assert [h.passage.page for h in hits] == [1]


def test_an_old_index_keeps_working_and_is_filled_in_later(tmp_path: Path) -> None:
    root = tmp_path / "data"
    plain = Store(root)
    plain.add("hr.pdf", PDF)
    with sqlite3.connect(root / "index.db") as db:  # what a version without vectors left behind
        db.execute("DROP TABLE vectors")
    store = Store(root, FakeEmbedder())  # type: ignore[arg-type]
    hits, mode = store.find("annual leave")
    assert (mode, hits[0].passage.page) == ("words only", 1)  # no vectors yet: still answers, by words
    assert store.build_vectors(lambda _: None) == 2
    assert store.find("vacation days?")[1] == "words and meaning"
    assert store.build_vectors(lambda _: None) == 0  # nothing left to do


def test_a_different_model_replaces_old_vectors(fake_store: Store) -> None:
    fake_store.add("hr.pdf", PDF)

    class Newer(FakeEmbedder):
        model_id = "fake@2"

    fake_store.embedder = Newer()  # type: ignore[assignment]
    assert fake_store.vectors("fake@2") is None
    assert fake_store.build_vectors(lambda _: None) == 2
    assert fake_store.vectors("fake@1") is None


def test_words_only_flag_skips_meaning(fake_store: Store) -> None:
    fake_store.add("hr.pdf", PDF)
    assert fake_store.find("vacation days?", words_only=True) == ([], "words only")


class Reply(io.BytesIO):
    def __enter__(self) -> "Reply":
        return self


def test_download_keeps_only_files_that_match_their_hash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    good = b"model bytes"
    monkeypatch.setattr(
        semantic,
        "FILES",
        (semantic.ModelFile("x/model.onnx", "model.onnx", hashlib.sha256(good).hexdigest(), len(good)),),
    )
    monkeypatch.setattr(semantic.urllib.request, "urlopen", lambda url, timeout: Reply(b"tampered!!!"))
    with pytest.raises(ModelError, match="SHA-256"):
        semantic.download(tmp_path, lambda _: None)
    assert list(tmp_path.iterdir()) == []  # nothing left behind, not even a partial file

    asked: list[str] = []

    def fetch(url: str, timeout: int) -> Reply:
        asked.append(url)
        return Reply(good)

    monkeypatch.setattr(semantic.urllib.request, "urlopen", fetch)
    semantic.download(tmp_path, lambda _: None)
    assert (tmp_path / "model.onnx").read_bytes() == good
    assert semantic.REVISION in asked[0]  # pinned, never "main"
    semantic.download(tmp_path, lambda _: None)
    assert len(asked) == 1  # a verified file is not fetched again


def test_oversized_download_is_stopped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(semantic, "FILES", (semantic.ModelFile("x", "m.onnx", "0" * 64, 4),))
    monkeypatch.setattr(semantic.urllib.request, "urlopen", lambda url, timeout: Reply(b"far too long"))
    with pytest.raises(ModelError, match="larger"):
        semantic.download(tmp_path, lambda _: None)


def test_load_explains_what_to_do(tmp_path: Path) -> None:
    pytest.importorskip("onnxruntime")
    with pytest.raises(ModelError, match="download-model"):
        semantic.load(tmp_path)
    (tmp_path / "model.onnx").write_bytes(b"x")
    (tmp_path / "tokenizer.json").write_bytes(b"x")
    with pytest.raises(ModelError):  # wrong size, so not treated as downloaded
        semantic.load(tmp_path)


@pytest.fixture(scope="module")
def real() -> semantic.Embedder:
    pytest.importorskip("onnxruntime")
    folder = Path(os.environ.get("ASKDOCS_MODEL_DIR", "does-not-exist"))
    if not semantic.is_downloaded(folder):
        pytest.skip("model not downloaded (set ASKDOCS_MODEL_DIR)")
    return semantic.load(folder)


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("network call attempted")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    yield


def test_real_model_finds_annual_leave_for_vacation_days(
    real: semantic.Embedder, tmp_path: Path, no_network: None
) -> None:
    store = Store(tmp_path / "data", real)
    store.add("hr.pdf", PDF)
    hits, mode = store.find("How many vacation days do staff get?")
    assert mode == "words and meaning"
    assert [h.passage.page for h in hits] == [1]
    assert store.find("What is the boiling point of nitrogen?")[0] == []


def test_real_vectors_have_unit_length(real: semantic.Embedder) -> None:
    (vector,) = real.embed(["annual leave"])
    assert len(vector) == real.dimensions
    assert abs(sum(x * x for x in vector) - 1) < 1e-4
