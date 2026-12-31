import http.client
import io
import json
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from make_samples import make_pdf
from pypdf import PdfReader, PdfWriter

from askdocs.cli import main
from askdocs.extract import DocumentError, chunk_pages, read_pages, safe_name, sentences
from askdocs.search import Passage, search, tokens
from askdocs.server import Server, make_server
from askdocs.store import Store

PDF = make_pdf([["The kettle holds two litres of water."], ["Descale the toaster every month."]])


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "data")


def test_sentences_respect_abbreviations_and_headings() -> None:
    text = "Leave\nDr. Quince signs it, e.g. on Monday. Then it is filed."
    assert sentences(text)[-2:] == ["Dr. Quince signs it, e.g. on Monday.", "Then it is filed."]


def test_chunks_keep_page_numbers_and_never_cross_pages() -> None:
    pages = ["One. Two. Three. Four. Five.", "", "Six is here."]
    chunks = chunk_pages(pages)
    assert [number for number, _ in chunks] == [1, 1, 3]
    assert chunks[0][1][-1] == chunks[1][1][0]  # one sentence of overlap
    assert chunks[-1][1] == ["Six is here."]


def test_pdf_pages_are_numbered_from_one(store: Store) -> None:
    store.add("kitchen.pdf", PDF)
    hit = search(store.passages(), "descaling the toaster")[0]
    assert (hit.passage.page, hit.highlight) == (2, {0})


def test_stemming() -> None:
    assert tokens("charges charged charging") == ["charg"] * 3


def test_ranking_prefers_the_phrase() -> None:
    passages = [
        Passage(1, "a", 1, ["The deposit is held for security reasons at the gate."]),
        Passage(1, "a", 2, ["The security deposit is held until the keys return."]),
    ]
    assert search(passages, "security deposit")[0].passage.page == 2


def test_refuses_weak_evidence(store: Store) -> None:
    store.add("kitchen.pdf", PDF)
    assert search(store.passages(), "What is the warranty on the kettle motor?") == []
    assert search(store.passages(), "the of and") == []


def encrypted() -> bytes:
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(PDF)))
    writer.encrypt("secret")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


@pytest.mark.parametrize(
    "name, data, message",
    [
        ("locked.pdf", encrypted(), "password"),
        ("broken.pdf", b"%PDF-1.4 nonsense", "damaged"),
        ("scan.pdf", make_pdf([[], []]), "scanned"),
        ("big.txt", b"x" * (26 * 1024 * 1024), "limit"),
        ("image.png", b"x", "supported"),
        ("latin.txt", b"\xff\xfe\xff", "UTF-8"),
    ],
)
def test_bad_files_say_why(name: str, data: bytes, message: str) -> None:
    with pytest.raises(DocumentError, match=message):
        read_pages(name, data)


def test_page_limit() -> None:
    with pytest.raises(DocumentError, match="pages"):
        read_pages("long.txt", b"a\f" * 2001)


def test_safe_names() -> None:
    assert safe_name("../../etc/passwd.txt") == "passwd.txt"
    assert safe_name("C:\\x\\..\\.hidden\x1b.pdf") == "hidden.pdf"
    with pytest.raises(DocumentError):
        safe_name("..")


def test_changed_file_replaces_the_old_one(store: Store) -> None:
    first, _ = store.add("note.txt", b"The code word is marmalade.")
    assert store.add("note.txt", b"The code word is marmalade.")[1] == "unchanged"
    with pytest.raises(DocumentError):
        store.add("note.txt", b"   ")  # a bad update keeps the old version
    second, state = store.add("note.txt", b"The code word is apricot.")
    assert state == "replaced"
    assert not search(store.passages(), "marmalade")
    assert search(store.passages(), "apricot")
    assert [p.name for p in store.files.iterdir()] == [store.path(second).name] != [store.path(first).name]


def test_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pdf = tmp_path / "kitchen.pdf"
    pdf.write_bytes(PDF)
    data = ["--data-dir", str(tmp_path / "data")]
    assert main([*data, "add", str(pdf)]) == 0
    assert main([*data, "ask", "toaster", "descale"]) == 0
    assert main([*data, "ask", "warranty"]) == 2
    assert main([*data, "list"]) == 0
    assert main([*data, "remove", "kitchen.pdf"]) == 0
    out = capsys.readouterr().out
    assert "page 2" in out and "#page=2" in out and "Not found" in out


@pytest.fixture
def server(store: Store) -> Iterator[Server]:
    running = make_server(store, 0)
    threading.Thread(target=running.serve_forever, daemon=True).start()
    yield running
    running.shutdown()
    running.server_close()


def call(server: Server, method: str, path: str, body: bytes | None = None, **headers: str) -> tuple[int, bytes]:
    port = server.server_address[1]
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    sent = {"Host": f"127.0.0.1:{port}", **{k.replace("_", "-"): v for k, v in headers.items()}}
    connection.request(method, path, body, sent)
    response = connection.getresponse()
    result = response.status, response.read()
    connection.close()
    return result


def test_server_refuses_other_websites(server: Server) -> None:
    own = f"http://127.0.0.1:{server.server_address[1]}"
    assert call(server, "GET", "/api/documents")[0] == 200
    assert call(server, "GET", "/api/documents", Host="evil.example")[0] == 403  # DNS rebinding
    assert call(server, "GET", "/api/documents", Origin="http://evil.example")[0] == 403
    assert call(server, "GET", "/api/documents", Sec_Fetch_Site="cross-site")[0] == 403
    question = json.dumps({"question": "kettle"}).encode()
    assert call(server, "POST", "/api/ask", question)[0] == 403  # writes must name their origin
    assert call(server, "POST", "/api/ask", question, Origin="null")[0] == 403
    assert call(server, "DELETE", "/api/documents/1", Origin="http://evil.example")[0] == 403
    assert call(server, "POST", "/api/ask", question, Origin=own)[0] == 200


def test_server_upload_ask_open_remove(server: Server) -> None:
    own = f"http://127.0.0.1:{server.server_address[1]}"
    status, body = call(server, "POST", "/api/documents", PDF, Origin=own, X_Filename="..%2Fkitchen.pdf")
    doc = json.loads(body)
    assert (status, doc["name"], doc["pages"]) == (200, "kitchen.pdf", 2)
    status, body = call(server, "POST", "/api/ask", b'{"question":"kettle litres"}', Origin=own)
    assert json.loads(body)[0]["page"] == 1
    assert call(server, "GET", f"/doc/{doc['id']}") == (200, PDF)
    assert call(server, "GET", "/doc/../index.db")[0] == 404
    assert call(server, "POST", "/api/documents", b"x", Origin=own, X_Filename="a.png")[0] == 422
    assert call(server, "POST", "/api/ask", b"[]", Origin=own)[0] == 400
    assert call(server, "DELETE", f"/api/documents/{doc['id']}", Origin=own)[0] == 200
    assert call(server, "GET", f"/doc/{doc['id']}")[0] == 404
