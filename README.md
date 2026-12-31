# askdocs

Put PDFs (or `.txt` / `.md` files) in, ask a question, and get the matching passages quoted with the file name and page number. Open the page to check it yourself. It is for anyone searching their own documents, and runs on your computer from the command line or a local web page.

This is **extractive search**. It matches words, ranks passages and quotes them. It does not understand, summarise or write answers. When too little of your question appears in any passage, it says **"Not found in these documents."**

Everything runs on your computer: no account, no API key, no network calls.

![The askdocs web page showing a quoted passage with its page number](docs/screenshot.png)

## Install

Needs Python 3.11 or newer.

```sh
git clone https://github.com/Ritesh-Dhekane/askdocs
cd askdocs
python -m venv .venv
.venv\Scripts\activate          # Windows
source .venv/bin/activate       # macOS, Linux
pip install .
```

## Use

```sh
askdocs add lease.pdf notes.md
askdocs ask "How big is the security deposit?"
askdocs list
askdocs remove lease.pdf
askdocs serve --open            # web page at http://127.0.0.1:8765/
```

`ask` prints up to three passages, each with its page and a `file://...#page=N` link. It exits with code 2 when nothing is found.

The index and a copy of each added file are kept in your user data folder (`%LOCALAPPDATA%\askdocs`, `~/Library/Application Support/askdocs` or `~/.local/share/askdocs`). Use `askdocs --data-dir PATH ...` to keep them elsewhere. `remove` deletes the copy and its index entries; your original file is never touched.

Adding a file whose name is already indexed replaces it if the content changed. That also applies to two different files that share a name.

## How it works

1. Text is extracted page by page (`pypdf`).
2. Each page is split into sentences, then into overlapping chunks of up to three sentences. A chunk never crosses a page, so the page number is exact.
3. Words are lower-cased, common words dropped and endings trimmed by a small stemmer.
4. Chunks are ranked with BM25, plus a boost when neighbouring question words are also neighbours in the text.
5. A chunk counts only if it holds at least half of the question's weight, where rare words weigh more and words found nowhere weigh the most. If no chunk does, you get "not found".
6. The sentences that match best are highlighted in the quoted passage.

## Evaluation

Three made-up documents (a company handbook, a mixer manual, a lease; 14 pages) and 36 questions: 26 with a known answer page and 10 that the documents do not answer. Run it with `python eval/run.py` after installing.

| Measure | Result |
|---|---|
| Right page ranked first | 14 / 26 (54%) |
| Right page in the top three | 15 / 26 (58%) |
| Unanswerable questions refused | 9 / 10 (90%) |

Read that as: **when your words differ from the document's words, it usually says "not found"**. "Vacation days" does not match "annual leave", "a pet" does not match "one cat or one small dog", "rent due" does not match "payable".

The refusal threshold is a trade-off. Measured on the same questions, a threshold of 0.3 instead of 0.5 finds more right pages in the top three (about 70%) but refuses only about half of the unanswerable ones. askdocs keeps 0.5 because a wrong passage presented as an answer is worse than "not found".

The questions were written by the author of the sample documents and are few, so treat the numbers as a rough guide. One stop-word omission ("needed") was fixed after the first run; it moved the top-three result from 14 to 15.

## Safety

- The web server listens on `127.0.0.1` only and checks `Host`, `Origin` and `Sec-Fetch-Site`, so another website cannot read your documents through your browser.
- It has no login: other programs and other users on the same computer can reach it while it runs.
- Document text is shown as text, never as HTML. Stored files get generated names.
- The index and file copies are not encrypted.
- Only add files you trust reasonably: PDF parsing is done by `pypdf`, and a hostile file could make it slow.

## Limits

- 25 MB and 2,000 pages per file.
- Scanned PDFs have no text; run OCR first. Password-protected PDFs are rejected.
- No synonyms and no spelling correction. English stop words and stemming only.
- Tables, columns, headers and footers come out as `pypdf` reads them; a heading may appear run into the sentence after it, and a sentence that continues onto the next page is split.
- Text and Markdown files count as one page unless they contain form feeds.
- Every question scans the whole index, which suits a personal shelf, not thousands of documents.
- `#page=N` links depend on the PDF viewer; some ignore the page part.

## Development

```sh
pip install -e ".[dev]"
pytest
mypy
python eval/run.py
python scripts/make_samples.py    # writes the sample PDFs to eval/samples/
```

## License

MIT

Author: [Ritesh Dhekane](https://ritesh-dhekane.github.io/)
