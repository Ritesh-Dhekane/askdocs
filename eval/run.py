"""Index the sample documents in a temporary folder and score the questions, in both modes.

python eval/run.py                  both modes, on the tuning set, the held-out set and all questions
python eval/run.py --sweep          the similarity threshold against the TUNING set only
python eval/run.py --threshold 0.4  score with another similarity threshold
Meaning search needs the extra and the model (see README); without them only words mode runs.
"""

import argparse
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from make_samples import write_samples  # noqa: E402
from questions import HELDOUT, QUESTIONS  # noqa: E402

from askdocs.search import MIN_SIMILARITY, Passage, search  # noqa: E402
from askdocs.semantic import Embedder, ModelError, cosine, load, model_dir  # noqa: E402
from askdocs.store import Store, default_data_dir  # noqa: E402

Question = tuple[str, str | None, int]


def score(
    passages: list[Passage],
    vectors: list[list[float]] | None,
    embedder: Embedder | None,
    questions: list[Question],
    threshold: float,
) -> tuple[list[int], list[str]]:
    """[first, top three, answerable, refused, unanswerable] and a list of misses."""
    at1 = at3 = refused = answerable = unanswerable = 0
    misses = []
    for question, doc, page in questions:
        similarity = None
        if embedder and vectors:
            similarity = cosine(embedder.embed([question])[0], vectors)
        found = [
            (h.passage.name, h.passage.page) for h in search(passages, question, 3, similarity, threshold)
        ]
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
    return [at1, at3, answerable, refused, unanswerable], misses


def line(name: str, r: list[int]) -> str:
    return (
        f"{name:<22} first {r[0]:>2}/{r[2]}  top three {r[1]:>2}/{r[2]}  refused {r[3]:>2}/{r[4]}"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--threshold", type=float, default=MIN_SIMILARITY)
    parser.add_argument("--sweep", action="store_true", help="vary the threshold on the tuning set")
    parser.add_argument("--misses", action="store_true", help="list every miss")
    args = parser.parse_args()

    embedder: Embedder | None = None
    try:
        embedder = load(model_dir(default_data_dir()))
    except ModelError as error:
        print(f"words mode only: {error}")
    with tempfile.TemporaryDirectory() as tmp:
        store = Store(Path(tmp) / "data", embedder)
        for path in write_samples(Path(tmp) / "samples"):
            store.add(path.name, path.read_bytes())
        passages = store.passages()
        vectors = store.vectors(embedder.model_id) if embedder else None

        if args.sweep and embedder:
            for t in (0.3, 0.35, 0.4, 0.45, 0.5, 0.55, 0.6, 0.65):
                print(line(f"threshold {t:.2f}", score(passages, vectors, embedder, QUESTIONS, t)[0]))
            return
        sets = {"tuning (36)": QUESTIONS, "held-out (24)": HELDOUT, "all (60)": QUESTIONS + HELDOUT}
        for title, questions in sets.items():
            print(f"\n{title}")
            for mode in ("words", "words and meaning") if embedder else ("words",):
                use = embedder if mode != "words" else None
                result, misses = score(passages, vectors, use, questions, args.threshold)
                print(line(mode, result))
                if args.misses:
                    for miss in misses:
                        print("   ", miss)


if __name__ == "__main__":
    main()
