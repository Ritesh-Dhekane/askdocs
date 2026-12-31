# askdocs

Put PDFs (or `.txt` / `.md` files) in, ask a question, and get the matching passages quoted with the file name and page number. Open the page to check it yourself. It is for anyone searching their own documents, and runs on your computer from the command line or a local web page.

This is **extractive search**. It ranks passages and quotes them. It does not summarise or write answers. By default it matches words. With an optional small model it also matches meaning, so "vacation days" can find "annual leave". When no passage is close enough to your question, it says **"Not found in these documents."**

Everything runs on your computer: no account, no API key. The only network use is `askdocs download-model`, which you run yourself, once, and only if you want search by meaning.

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

Optional extras:

```sh
pip install ".[semantic]"       # search by meaning
askdocs download-model          # fetches the model once, about 90 MB
pip install ".[mcp]"            # MCP server for AI assistants and other MCP clients
```

Without the extras askdocs matches words only, as it did before. With `[semantic]` installed it still matches words only until you run `askdocs download-model`.

## Use

```sh
askdocs add lease.pdf notes.md
askdocs ask "How big is the security deposit?"
askdocs ask --words-only "..."  # words only, even when the model is installed
askdocs list
askdocs remove lease.pdf
askdocs serve --open            # web page at http://127.0.0.1:8765/
askdocs mcp                     # MCP server on stdin/stdout, read-only
```

`ask` prints up to three passages, each with its page and a `file://...#page=N` link. It exits with code 2 when nothing is found.

The index and a copy of each added file are kept in your user data folder (`%LOCALAPPDATA%\askdocs`, `~/Library/Application Support/askdocs` or `~/.local/share/askdocs`). Use `askdocs --data-dir PATH ...` to keep them elsewhere. `remove` deletes the copy and its index entries; your original file is never touched.

`askdocs download-model` fetches two files (`model.onnx` and `tokenizer.json` of [all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2), Apache-2.0) from one fixed revision, checks each against a SHA-256 written in the source, and keeps a file only if it matches. It then builds vectors for the documents you already added. They go into the same `index.db` as the text. The model is stored in a `model` folder inside the data folder, or in the folder named by the `ASKDOCS_MODEL_DIR` environment variable. Every command that loads the model checks the hashes again first.

Indexes made before this feature keep working: they search by words until `download-model` has filled in their vectors. If the pinned model ever changes, running `download-model` again replaces the old vectors.

Adding a file whose name is already indexed replaces it if the content changed. That also applies to two different files that share a name.

## How it works

1. Text is extracted page by page (`pypdf`).
2. Each page is split into sentences, then into overlapping chunks of up to three sentences. A chunk never crosses a page, so the page number is exact.
3. Words are lower-cased, common words dropped and endings trimmed by a small stemmer.
4. Chunks are ranked with BM25, plus a boost when neighbouring question words are also neighbours in the text.
5. A chunk counts only if it holds at least half of the question's weight, where rare words weigh more and words found nowhere weigh the most. If no chunk does, you get "not found".
6. The sentences that match best are highlighted in the quoted passage.

With the model installed, three things change:

- **Meaning.** Each chunk and the question become a list of 384 numbers (a vector) made by the model, which runs on the CPU with `onnxruntime`; there is no PyTorch. A chunk's similarity to the question is the cosine of the two vectors.
- **Rank fusion.** The chunks are ranked twice, once by BM25 and once by similarity. Each chunk gets `1/(60+rank)` from each ranking and the two are added (reciprocal rank fusion, constant 60). Only the order in each ranking matters, so the two scores never have to be put on one scale.
- **Refusal.** A chunk is still kept if it passes the word test of step 5. It is also kept if its similarity to the question is at least 0.5. A chunk that passes neither is dropped. If none is kept you get "not found". A chunk found by meaning alone shares no words with the question, so the whole chunk is quoted, not one sentence.

## Evaluation

Three made-up documents (a company handbook, a mixer manual, a lease; 14 pages) and 60 questions: 43 with a known answer page and 17 that the documents do not answer. Run it with `python eval/run.py` after installing (`--misses` lists every miss).

The questions come in two sets:

- **Tuning set**, 36 questions (26 answerable, 10 not). The similarity threshold was chosen on these only (`python eval/run.py --sweep`).
- **Held-out set**, 24 questions (17 answerable, 7 not). They were written and committed before any meaning search code existed, and were scored only after the threshold was fixed.

The rule for the threshold was set before looking at the held-out set: the lowest value that still refuses 9 of the 10 unanswerable tuning questions, as words mode does. On the tuning set:

| Similarity threshold | 0.40 | 0.45 | 0.50 | 0.55 | 0.60 |
|---|---|---|---|---|---|
| Right page first (of 26) | 23 | 22 | **21** | 17 | 17 |
| Unanswerable refused (of 10) | 7 | 8 | **9** | 9 | 9 |

Results at 0.50. "First" is the right page ranked first, "top 3" is the right page among the three results, "refused" is unanswerable questions that got "not found":

| | Words only | Words and meaning |
|---|---|---|
| **Tuning set** first | 14 / 26 | 21 / 26 |
| top 3 | 15 / 26 | 21 / 26 |
| refused | 9 / 10 | 9 / 10 |
| **Held-out set** first | 9 / 17 | 11 / 17 |
| top 3 | 10 / 17 | 13 / 17 |
| refused | 7 / 7 | 7 / 7 |
| **All 60** first | 23 / 43 | 32 / 43 |
| top 3 | 25 / 43 | 34 / 43 |
| refused | 16 / 17 | 16 / 17 |

Read that as: **meaning search finds the right page more often, and it does not refuse any fewer unanswerable questions.** "Vacation days" now finds "annual leave", and the held-out question "Do I get paid for leftover holiday when I leave?" finds the handbook page about leaving. The one unanswerable question that both modes answer wrongly is "How many sick days can I carry over?": the handbook has sick leave and carry-over on the same page, and the question asks for something it does not say.

Where it is worse or still wrong:

- On the held-out set meaning search ranked a page lower than words did once: for "Who may operate the machine?" words put the right page first, and words and meaning put it second.
- Some questions are refused by both modes although the answer is there. "What should I do when the machine shows E3?" has the exact code "E3", but the question's other words (machine, shows) are not in the passage and the meaning is not close enough. "Who fixes a leaking pipe inside the wall?" and "Can I rent the flat to someone else?" (the lease says "subletting") are refused too. On the tuning set "When do I need a doctor's note?" is still refused as well.
- "How much notice can I give during the trial period?" gets the wrong page in both modes. Words mode returns only the lease's notice clause. Words and meaning returns the handbook's resignation page first and the lease second, and never the probation page.
- The threshold is a trade-off. Below 0.50 more right pages are found and more unanswerable questions get a passage (7 of 10 refused at 0.40). askdocs keeps 0.50 because a wrong passage presented as an answer is worse than "not found".
- The same author wrote both question sets and the documents, the documents are short, and 17 answerable held-out questions are few: one question moves the held-out figure by about six points. Treat the numbers as a rough guide, not a promise for your documents.
- On the author's computer one `askdocs ask` took about 3 seconds with the model and about 1 second with `--words-only`, because the model is loaded and its files are checked on every call.

## MCP server

`askdocs mcp` speaks the Model Context Protocol over stdin and stdout, so an MCP client can search your documents. Install it with `pip install ".[mcp]"`. A client configuration looks like this (add `"--data-dir", "PATH"` before `"mcp"` to use another index):

```json
{ "mcpServers": { "askdocs": { "command": "askdocs", "args": ["mcp"] } } }
```

It has two tools:

- `list_documents`: the indexed file names and page counts.
- `search_documents(question, limit=3)`: up to `limit` passages (at most 10), each with `file`, `page`, the best-matching `quote` and the whole `passage`. When nothing is close enough it returns `found: false` and "Not found in these documents."

The server is read-only. No tool adds, removes, opens or names a file, and none takes a path. It uses meaning search when the model and vectors are ready and words only otherwise; the result says which (`search`). It never builds vectors itself. The index is changed only by `askdocs add`, `remove` and `download-model`, or the web page.

Document text is data. It is returned inside plain text fields with a note saying so, and control characters are removed. askdocs cannot make a client treat it that way, though: if your client passes these quotes to a language model, a hostile document could contain sentences written to steer it. Only index documents you trust. The server has no login; whoever runs it as your user has your index. `tests/test_mcp.py` runs a real client session against it.

## Safety

- The web server listens on `127.0.0.1` only and checks `Host`, `Origin` and `Sec-Fetch-Site`, so another website cannot read your documents through your browser.
- It has no login: other programs and other users on the same computer can reach it while it runs.
- `download-model` is the only code that uses the network. It contacts `huggingface.co` for one fixed revision and discards any file whose SHA-256 differs. Everything else works offline; `tests/test_semantic.py` runs a search with network calls blocked.
- Document text is shown as text, never as HTML. Stored files get generated names.
- The index and file copies are not encrypted.
- Only add files you trust reasonably: PDF parsing is done by `pypdf`, and a hostile file could make it slow.

## Limits

- 25 MB and 2,000 pages per file.
- Scanned PDFs have no text; run OCR first. Password-protected PDFs are rejected.
- No spelling correction. Words mode has no synonyms; meaning mode finds some, not all (see Evaluation). The model is trained on English and cuts text longer than 256 word pieces, so other languages and very long sentences search poorly.
- Tables, columns, headers and footers come out as `pypdf` reads them; a heading may appear run into the sentence after it, and a sentence that continues onto the next page is split.
- Text and Markdown files count as one page unless they contain form feeds.
- Every question scans the whole index (and, with meaning search, every vector), which suits a personal shelf, not thousands of documents.
- Meaning search needs about 90 MB of disk for the model, plus 384 numbers (1.5 KB) per passage in the index.
- `#page=N` links depend on the PDF viewer; some ignore the page part.

## Development

```sh
pip install -e ".[dev,semantic,mcp]"
pytest                            # tests for the extras are skipped when they are not installed
mypy
python eval/run.py                # meaning rows appear once the model is downloaded
python scripts/make_samples.py    # writes the sample PDFs to eval/samples/
```

Tests that use the real model run when `ASKDOCS_MODEL_DIR` points at a folder with the downloaded model.

## License

MIT

Author: [Ritesh Dhekane](https://ritesh-dhekane.github.io/)
