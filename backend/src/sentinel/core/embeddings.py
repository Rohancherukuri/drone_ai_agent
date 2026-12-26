"""Sentence vectors for the frame index. Both options give 384 numbers so the schema is the same."""

from __future__ import annotations

import asyncio
import hashlib
import os
import re
from pathlib import Path
from typing import Protocol

import numpy as np

DIM = 384
RELATED = {"truck": "vehicle pickup", "pickup": "vehicle truck", "van": "vehicle", "car": "vehicle", "suv": "vehicle", "vehicle": "truck car van",
           "f150": "ford truck vehicle", "worker": "person", "man": "person", "intruder": "person", "someone": "person", "people": "person",
           "backpack": "bag item", "bag": "backpack item", "smoke": "fire hazard", "fire": "smoke hazard",
           "climbing": "fence breach", "lying": "fallen collapsed", "fallen": "lying", "collapsed": "lying"}


class Embedder(Protocol):
    """Turns sentences into vectors."""

    name: str

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """One 384-number unit vector per text."""
        ...


class HashEmbedder:
    """Needs no download. Words, letter triples and a small synonym list hashed into a vector.

    Finds near-spellings and listed synonyms, not real paraphrases. Use fastembed for those.
    """

    name = "hash"

    def _one(self, text: str) -> list[float]:
        """Embed a single text."""
        vector = np.zeros(DIM)

        def add(token: str, weight: float) -> None:
            h = int.from_bytes(hashlib.blake2b(token.encode(), digest_size=8).digest(), "little")
            vector[h % DIM] += weight if h >> 63 else -weight

        for word in re.findall(r"[a-z0-9]+", text.lower()):
            word = word.removesuffix("s") if len(word) > 3 else word
            add(word, 1.0)
            for other in RELATED.get(word, "").split():
                add(other, 0.5)
            for i in range(len(word) - 2):
                add("#" + word[i : i + 3], 0.25)
        norm = np.linalg.norm(vector)
        if norm == 0:
            vector[0] = 1.0  # no words at all: any fixed direction will do
            return vector.tolist()
        return (vector / norm).tolist()

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """One vector per text."""
        return [self._one(t) for t in texts]


class FastEmbedder:
    """BGE-small-en-v1.5 (MIT) on CPU through ONNX. Downloads on first use."""

    name = "bge-small-en-v1.5"

    def __init__(self) -> None:
        from fastembed import TextEmbedding

        # The library's default cache is a temporary folder, which would mean downloading again and again.
        cache = os.environ.get("FASTEMBED_CACHE_PATH") or str(Path.home() / ".cache" / "fastembed")
        self._model = TextEmbedding("BAAI/bge-small-en-v1.5", cache_dir=cache)

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """One vector per text, computed off the event loop."""
        return await asyncio.to_thread(lambda: [v.tolist() for v in self._model.embed(texts)])


def make_embedder(kind: str) -> Embedder:
    """Build the embedder named in the settings."""
    return FastEmbedder() if kind == "fastembed" else HashEmbedder()
