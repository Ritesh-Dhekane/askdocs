"""Search by meaning: a small sentence-embedding model run with onnxruntime, no PyTorch.

Optional: needs `pip install "askdocs[semantic]"` and one explicit `askdocs download-model`.
The model is fetched only by `download`, from a fixed revision, and every file is checked
against a SHA-256 written below. Nothing else in askdocs touches the network.
"""

import hashlib
import os
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO = "sentence-transformers/all-MiniLM-L6-v2"  # Apache-2.0
REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
MAX_TOKENS = 256
BATCH = 32


@dataclass(frozen=True)
class ModelFile:
    remote: str  # path inside the repository
    local: str
    sha256: str
    size: int


FILES = (
    ModelFile(
        "onnx/model.onnx",
        "model.onnx",
        "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452",
        90405214,
    ),
    ModelFile(
        "tokenizer.json",
        "tokenizer.json",
        "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037",
        466247,
    ),
)


class ModelError(Exception):
    """The model cannot be used; the message says what to do."""


class NotInstalled(ModelError):
    """The optional extra is missing, so askdocs behaves as it did before meaning search."""


def model_dir(data_dir: Path) -> Path:
    """ASKDOCS_MODEL_DIR lets several data folders share one download."""
    override = os.environ.get("ASKDOCS_MODEL_DIR")
    return Path(override) if override else data_dir / "model"


def _digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(1 << 20):
            sha.update(block)
    return sha.hexdigest()


def is_downloaded(folder: Path) -> bool:
    return all((folder / f.local).is_file() and (folder / f.local).stat().st_size == f.size for f in FILES)


def download(folder: Path, say: Callable[[str], None] = print) -> None:
    """Fetch the pinned files. Each is hashed while it arrives and kept only if it matches."""
    folder.mkdir(parents=True, exist_ok=True)
    for f in FILES:
        target = folder / f.local
        if target.is_file() and _digest(target) == f.sha256:
            say(f"already here and verified: {f.local}")
            continue
        url = f"https://huggingface.co/{REPO}/resolve/{REVISION}/{f.remote}"
        say(f"downloading {f.local} ({f.size / 1e6:.1f} MB) from {url}")
        partial = target.with_name(target.name + ".part")
        sha = hashlib.sha256()
        size = 0
        try:
            with urllib.request.urlopen(url, timeout=60) as reply, partial.open("wb") as out:  # noqa: S310
                while block := reply.read(1 << 20):
                    size += len(block)
                    if size > f.size:
                        raise ModelError(f"{f.local} is larger than expected; stopped.")
                    sha.update(block)
                    out.write(block)
            if sha.hexdigest() != f.sha256:
                raise ModelError(f"{f.local} does not match its SHA-256; it was discarded.")
            partial.replace(target)
        except OSError as error:
            raise ModelError(f"could not download {f.local}: {error}") from error
        finally:
            partial.unlink(missing_ok=True)
        say(f"verified: {f.local}")


class Embedder:
    """Turns text into unit-length vectors. Load it with `load`."""

    model_id = f"{REPO}@{REVISION[:12]}"
    dimensions = 384

    def __init__(self, folder: Path) -> None:
        import onnxruntime
        from tokenizers import Tokenizer

        options = onnxruntime.SessionOptions()
        options.log_severity_level = 3
        self._session = onnxruntime.InferenceSession(
            str(folder / "model.onnx"), options, providers=["CPUExecutionProvider"]
        )
        self._tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self._tokenizer.enable_truncation(MAX_TOKENS)
        self._tokenizer.enable_padding()
        self._wanted = {i.name for i in self._session.get_inputs()}

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        import numpy as np

        out: list[list[float]] = []
        for start in range(0, len(texts), BATCH):
            encoded = self._tokenizer.encode_batch(list(texts[start : start + BATCH]))
            feed: dict[str, Any] = {
                "input_ids": np.array([e.ids for e in encoded], dtype=np.int64),
                "attention_mask": np.array([e.attention_mask for e in encoded], dtype=np.int64),
                "token_type_ids": np.array([e.type_ids for e in encoded], dtype=np.int64),
            }
            tokens = self._session.run(None, {k: v for k, v in feed.items() if k in self._wanted})[0]
            mask = feed["attention_mask"][:, :, None].astype(np.float32)
            mean = (tokens * mask).sum(axis=1) / np.maximum(mask.sum(axis=1), 1e-9)
            mean /= np.maximum(np.linalg.norm(mean, axis=1, keepdims=True), 1e-12)
            out.extend(row.astype(np.float32).tolist() for row in mean)
        return out


def load(folder: Path) -> Embedder:
    """Raises ModelError with the reason and the fix if meaning search cannot be used."""
    try:
        import numpy  # noqa: F401
        import onnxruntime  # noqa: F401
        import tokenizers  # noqa: F401
    except ImportError as error:
        raise NotInstalled('Search by meaning is not installed. Run: pip install "askdocs[semantic]"') from error
    if not is_downloaded(folder):
        raise ModelError("The model is not downloaded yet. Run: askdocs download-model")
    for f in FILES:  # a 90 MB hash takes well under a second
        if _digest(folder / f.local) != f.sha256:
            raise ModelError(f"{f.local} does not match its SHA-256. Delete the model folder and run: askdocs download-model")
    return Embedder(folder)


def cosine(question: list[float], vectors: Sequence[list[float]]) -> list[float]:
    """Vectors are unit length, so the dot product is the cosine."""
    return [sum(a * b for a, b in zip(question, v)) for v in vectors]
