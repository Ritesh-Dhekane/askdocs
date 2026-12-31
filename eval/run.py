"""Index the sample documents in a temporary folder and score the questions."""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from make_samples import write_samples  # noqa: E402
from questions import QUESTIONS  # noqa: E402

from askdocs.search import search  # noqa: E402
from askdocs.store import Store  # noqa: E402


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        store = Store(Path(tmp) / "data")
        for path in write_samples(Path(tmp) / "samples"):
            store.add(path.name, path.read_bytes())
        passages = store.passages()
        at1 = at3 = refused = answerable = unanswerable = 0
        misses = []
        for question, doc, page in QUESTIONS:
            found = [(h.passage.name, h.passage.page) for h in search(passages, question)]
            if doc is None:
                unanswerable += 1
                refused += not found
                if found:
                    misses.append(f"should refuse: {question!r} -> {found[0]}")
                continue
            answerable += 1
            at1 += (doc, page) in found[:1]
            at3 += (doc, page) in found
            if (doc, page) not in found[:1]:
                got = f"{found} (wanted {doc} p.{page})" if found else "refused"
                misses.append(f"not first: {question!r} -> {got}")
    print(f"hit rate @1: {at1}/{answerable} = {at1 / answerable:.0%}")
    print(f"hit rate @3: {at3}/{answerable} = {at3 / answerable:.0%}")
    print(f"correct refusals: {refused}/{unanswerable} = {refused / unanswerable:.0%}")
    for miss in misses:
        print(" ", miss)


if __name__ == "__main__":
    main()
