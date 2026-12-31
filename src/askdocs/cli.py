import argparse
import sys
import webbrowser
from pathlib import Path

from askdocs.extract import MAX_BYTES, DocumentError
from askdocs.semantic import Embedder, ModelError, NotInstalled, download, load, model_dir
from askdocs.server import make_server
from askdocs.store import Store, default_data_dir

NOT_FOUND = "Not found in these documents."


def _clean(text: str) -> str:
    """Document text must not be able to send terminal escape sequences."""
    return "".join(c for c in text if c.isprintable())


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="askdocs", description="Offline search with page citations.")
    parser.add_argument("--data-dir", type=Path, default=default_data_dir(), help="where the index lives")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("add", help="index files").add_argument("files", nargs="+", type=Path)
    ask = commands.add_parser("ask", help="find passages that answer a question")
    ask.add_argument("question", nargs="+")
    ask.add_argument("--words-only", action="store_true", help="match words only, as before")
    commands.add_parser(
        "download-model",
        help="fetch the model for search by meaning (about 90 MB, the only network use) and index with it",
    )
    commands.add_parser("list", help="show indexed documents")
    commands.add_parser("remove", help="forget a document").add_argument("name")
    commands.add_parser("mcp", help="serve search to an MCP client over stdio (read-only)")
    serve = commands.add_parser("serve", help="open the web page on this computer only")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--open", action="store_true", help="open it in the browser")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")  # legacy Windows code pages
    folder = model_dir(args.data_dir)

    if args.command == "download-model":
        try:
            load(folder)
        except NotInstalled as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        except ModelError:
            pass  # not downloaded yet, which is why we are here
        try:
            download(folder)
            embedder: Embedder | None = load(folder)
        except ModelError as error:
            print(f"error: {_clean(str(error))}", file=sys.stderr)
            return 1
        store = Store(args.data_dir, embedder)
        built = store.build_vectors()
        print(f"model ready. {built} passages indexed by meaning.")
        return 0

    embedder = None
    hint = ""
    if args.command in ("add", "ask", "serve", "mcp") and not getattr(args, "words_only", False):
        try:
            embedder = load(folder)
        except NotInstalled:
            pass  # same as before: words only, nothing to say
        except ModelError as error:
            hint = str(error)
    store = Store(args.data_dir, embedder)
    if args.command == "mcp":
        try:
            from askdocs.mcp_server import run
        except ImportError:
            print('error: the MCP server is not installed. Run: pip install "askdocs[mcp]"', file=sys.stderr)
            return 1
        run(store)
        return 0

    if args.command == "add":
        failed = False
        for path in args.files:
            try:
                if path.stat().st_size > MAX_BYTES:
                    raise DocumentError(f"{path.name}: larger than the size limit.")
                doc, state = store.add(path.name, path.read_bytes())
            except (DocumentError, OSError) as error:
                print(f"error: {_clean(str(error))}", file=sys.stderr)
                failed = True
                continue
            note = f", {doc.empty_pages} without text" if doc.empty_pages else ""
            print(f"{state}: {doc.name} ({doc.pages} pages{note})")
        return int(failed)

    if args.command == "ask":
        documents = {d.id: d for d in store.documents()}
        if not documents:
            print("No documents yet. Add one with: askdocs add file.pdf")
            return 1
        hits, mode = store.find(" ".join(args.question), words_only=args.words_only)
        if embedder and mode == "words only" and not args.words_only:
            hint = "Some passages have no meaning vectors yet. Run: askdocs download-model"
        if hint and not args.words_only:
            print(f"note: searching words only. {hint}", file=sys.stderr)
        if not hits:
            print(NOT_FOUND)
            return 2
        for rank, hit in enumerate(hits, 1):
            quote = " ".join(s for i, s in enumerate(hit.passage.sentences) if i in hit.highlight)
            url = store.path(documents[hit.passage.doc_id]).resolve().as_uri()
            print(f'{rank}. {hit.passage.name}, page {hit.passage.page}\n   "{_clean(quote)}"')
            print(f"   {url}#page={hit.passage.page}")
        return 0

    if args.command == "list":
        for doc in store.documents():
            print(f"{doc.name}  ({doc.pages} pages)")
        return 0

    if args.command == "remove":
        match = next((d for d in store.documents() if d.name == args.name), None)
        if not match:
            print(f"error: no document named {_clean(args.name)}", file=sys.stderr)
            return 1
        store.remove(match)
        print(f"removed: {match.name}")
        return 0

    try:
        server = make_server(store, args.port)
    except OSError as error:
        print(f"error: cannot listen on port {args.port}: {error}", file=sys.stderr)
        return 1
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"askdocs is at {url} (Ctrl+C to stop)", flush=True)
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
