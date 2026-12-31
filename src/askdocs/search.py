"""BM25 ranking with a phrase boost, and the evidence check that allows a refusal."""

import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

K1 = 1.2
B = 0.75
PHRASE_BOOST = 0.5
# Share of the question's term weight that the best passage must contain.
MIN_COVERAGE = 0.5
# Meaning search: a passage whose words fail the coverage test still counts if its cosine
# similarity to the question is at least this. Set on the tuning questions (see README).
MIN_SIMILARITY = 0.5
# Reciprocal rank fusion constant. 60 is the usual value from the paper that introduced it.
RRF_K = 60

STOP_WORDS = frozenset(
    "a about after all also am an and any are as at be been before being but by can could did do "
    "does doing for from get gets had has have having he her his how i if in into is it its long "
    "many may me might much must my need needed needs no not of on one or our should so some such than "
    "that the their them then there these they this those to under until up was we were what when "
    "where which who whom why will with within would you your".split()
)


def stem(word: str) -> str:
    """Deliberately small suffix stripping; it only has to treat both sides the same way."""
    if len(word) <= 3 or not word.isalpha():
        return word
    if word.endswith("ies"):
        word = word[:-3] + "y"
    elif word.endswith("sses"):
        word = word[:-2]
    elif word.endswith("s") and not word.endswith(("ss", "us", "is")):
        word = word[:-1]
    for suffix in ("ing", "ed"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            word = word[: -len(suffix)]
            if word[-1] == word[-2] and word[-1] not in "lsz":
                word = word[:-1]
            break
    if len(word) > 3 and word.endswith("e"):
        word = word[:-1]
    return word


def tokens(text: str) -> list[str]:
    words = re.findall(r"[^\W_]+", text.lower().replace("’", "'").replace("'s", ""))
    return [stem(w) for w in words if w not in STOP_WORDS]


@dataclass
class Passage:
    doc_id: int
    name: str
    page: int
    sentences: list[str]


@dataclass
class Hit:
    passage: Passage
    score: float
    coverage: float
    highlight: set[int]  # indexes into passage.sentences
    index: int = 0  # position of the passage in the list that was searched


def search(
    passages: list[Passage],
    question: str,
    limit: int = 3,
    similarity: Sequence[float] | None = None,
    min_similarity: float = MIN_SIMILARITY,
) -> list[Hit]:
    """Best passages, one per page. An empty list means "not found in these documents".

    `similarity` holds the cosine similarity of the question to each passage (same order), or is
    None for word matching only. With it, a passage is kept when its words cover the question
    (as before) or its meaning is close enough; kept passages are ordered by reciprocal rank fusion
    of the BM25 order and the similarity order."""
    query = list(dict.fromkeys(tokens(question)))
    if not passages or (not query and similarity is None):
        return []
    # shortcut: tokenises every passage per question; store an inverted index if libraries get big
    docs = [tokens(" ".join(p.sentences)) for p in passages]
    counts = [Counter(d) for d in docs]
    n = len(docs)
    average = sum(map(len, docs)) / n or 1.0
    df = {t: sum(t in c for c in counts) for t in query}
    idf = {t: math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5)) for t in query}
    total = sum(idf.values()) or 1.0
    ordered = tokens(question)
    pairs = {(a, b) for a, b in zip(ordered, ordered[1:]) if a != b}

    hits: list[Hit] = []
    for index, (passage, words, count) in enumerate(zip(passages, docs, counts)):
        score = sum(
            idf[t] * count[t] * (K1 + 1) / (count[t] + K1 * (1 - B + B * len(words) / average))
            for t in query
            if t in count
        )
        if not score:
            continue
        adjacent = set(zip(words, words[1:]))
        score += PHRASE_BOOST * sum(idf[a] + idf[b] for a, b in pairs & adjacent)
        coverage = sum(idf[t] for t in query if t in count) / total
        hits.append(Hit(passage, score, coverage, set(), index))

    hits.sort(key=lambda h: h.score, reverse=True)
    if similarity is None:
        hits = [h for h in hits if h.coverage >= MIN_COVERAGE]
    else:
        hits = _fuse(passages, hits, similarity, min_similarity)
    best: dict[tuple[int, int], Hit] = {}
    for hit in hits:
        best.setdefault((hit.passage.doc_id, hit.passage.page), hit)
    top = list(best.values())[:limit]
    for hit in top:
        hit.highlight = _highlight(hit.passage.sentences, idf)
    return top


def _fuse(
    passages: list[Passage],
    word_hits: list[Hit],
    similarity: Sequence[float],
    min_similarity: float,
) -> list[Hit]:
    """Reciprocal rank fusion: each ranking gives a passage 1 / (RRF_K + rank), the two are added.
    Only the order matters, so BM25 scores and cosines never need to share a scale."""
    by_meaning = sorted(range(len(passages)), key=lambda i: similarity[i], reverse=True)
    fused = [0.0] * len(passages)
    for rank, index in enumerate(by_meaning, 1):
        fused[index] += 1 / (RRF_K + rank)
    by_index = {h.index: h for h in word_hits}
    for rank, hit in enumerate(word_hits, 1):
        fused[hit.index] += 1 / (RRF_K + rank)
    kept: list[Hit] = []
    for index in range(len(passages)):
        hit = by_index.get(index) or Hit(passages[index], 0.0, 0.0, set(), index)
        if hit.coverage >= MIN_COVERAGE or similarity[index] >= min_similarity:
            hit.score = fused[index]
            kept.append(hit)
    kept.sort(key=lambda h: h.score, reverse=True)
    return kept


def _highlight(sents: list[str], idf: dict[str, float]) -> set[int]:
    """The strongest sentence, plus a second one only if it adds question terms.
    A passage found by meaning alone shares no question words, so all of it is shown."""
    found = [set(tokens(s)) & idf.keys() for s in sents]
    if not any(found):
        return set(range(len(sents)))
    first = max(range(len(sents)), key=lambda i: sum(idf[t] for t in found[i]))
    chosen = {first}

    def gain(i: int) -> float:
        return sum(idf[t] for t in found[i] - found[first])

    second = max(range(len(sents)), key=gain)
    if gain(second) > 0:
        chosen.add(second)
    return chosen
