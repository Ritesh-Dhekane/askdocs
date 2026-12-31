"""Local web server: loopback only, and closed to requests from other websites."""

import json
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from typing import Any
from urllib.parse import unquote, urlsplit

from askdocs.extract import MAX_BYTES, DocumentError
from askdocs.search import search
from askdocs.store import Store

STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}
CSP = "default-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, store: Store, port: int) -> None:
        super().__init__(("127.0.0.1", port), Handler)
        self.store = store


class Handler(BaseHTTPRequestHandler):
    server: Server
    timeout = 60

    def log_message(self, format: str, *args: Any) -> None:
        pass  # questions and file names stay out of the terminal

    def _send(self, status: int, body: bytes, content_type: str, headers: dict[str, str] | None = None) -> None:
        self.send_response(status)
        for key, value in {
            "Content-Type": content_type,
            "Content-Length": str(len(body)),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "same-origin",
            "Cross-Origin-Resource-Policy": "same-origin",
            **(headers or {}),
        }.items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data: object, status: int = 200) -> None:
        self._send(status, json.dumps(data).encode(), "application/json")

    def _error(self, status: int, message: str) -> None:
        self.close_connection = True
        self._json({"error": message}, status)

    def _allowed(self, writing: bool) -> bool:
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin")
        ok = (
            host in hosts  # stops DNS rebinding
            and (origin == f"http://{host}" if writing or origin is not None else True)
            and self.headers.get("Sec-Fetch-Site") in (None, "same-origin", "none")
        )
        if not ok:
            self._error(HTTPStatus.FORBIDDEN, "Request refused: it did not come from the askdocs page.")
        return ok

    def _body(self, limit: int) -> bytes | None:
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            length = -1
        if length < 0:
            self._error(HTTPStatus.LENGTH_REQUIRED, "Missing length.")
        elif length > limit:
            self._error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Too large.")
        else:
            return self.rfile.read(length)
        return None

    def do_GET(self) -> None:
        if not self._allowed(writing=False):
            return
        path = urlsplit(self.path).path
        store = self.server.store
        if path in STATIC:
            name, content_type = STATIC[path]
            body = resources.files("askdocs").joinpath("static", name).read_bytes()
            self._send(200, body, content_type, {"Content-Security-Policy": CSP})
        elif path == "/api/documents":
            self._json([vars(d) for d in store.documents()])
        elif (match := re.fullmatch(r"/doc/(\d{1,12})", path)) and (doc := store.get(int(match[1]))):
            # The file name on disk comes from the database id, never from the request.
            kind = "application/pdf" if doc.name.lower().endswith(".pdf") else "text/plain; charset=utf-8"
            self._send(200, store.path(doc).read_bytes(), kind, {"Content-Disposition": "inline"})
        else:
            self._error(HTTPStatus.NOT_FOUND, "Not found.")

    def do_POST(self) -> None:
        if not self._allowed(writing=True):
            return
        path = urlsplit(self.path).path
        store = self.server.store
        if path == "/api/documents":
            data = self._body(MAX_BYTES)
            if data is None:
                return
            try:
                doc, state = store.add(unquote(self.headers.get("X-Filename", "")), data)
            except DocumentError as error:
                self._json({"error": str(error)}, HTTPStatus.UNPROCESSABLE_ENTITY)
                return
            self._json({"state": state, **vars(doc)})
        elif path == "/api/ask":
            data = self._body(10_000)
            if data is None:
                return
            try:
                question = json.loads(data)["question"]
                assert isinstance(question, str)
            except (ValueError, KeyError, TypeError, AssertionError):
                self._error(HTTPStatus.BAD_REQUEST, "Send a question.")
                return
            self._json(
                [
                    {
                        "doc_id": h.passage.doc_id,
                        "name": h.passage.name,
                        "page": h.passage.page,
                        "sentences": [
                            {"text": s, "hit": i in h.highlight} for i, s in enumerate(h.passage.sentences)
                        ],
                    }
                    for h in search(store.passages(), question)
                ]
            )
        else:
            self._error(HTTPStatus.NOT_FOUND, "Not found.")

    def do_DELETE(self) -> None:
        if not self._allowed(writing=True):
            return
        match = re.fullmatch(r"/api/documents/(\d{1,12})", urlsplit(self.path).path)
        doc = self.server.store.get(int(match[1])) if match else None
        if not doc:
            self._error(HTTPStatus.NOT_FOUND, "Not found.")
            return
        self.server.store.remove(doc)
        self._json({})


def make_server(store: Store, port: int) -> Server:
    return Server(store, port)
