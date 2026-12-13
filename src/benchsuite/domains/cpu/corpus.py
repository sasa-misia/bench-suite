"""Deterministic mixed corpus for the compression benchmark: text-like, structured binary and
incompressible parts, generated from a fixed seed (same bytes everywhere, nothing downloaded)."""

from __future__ import annotations

import hashlib
import string

import numpy as np

from benchsuite.parameters.cpu import (
    CORPUS_BINARY_SHARE_PCT,
    CORPUS_RECORD_BYTES,
    CORPUS_SIGNAL_DECIMALS,
    CORPUS_TEXT_SHARE_PCT,
    CORPUS_VOCABULARY,
    CORPUS_WORD_MAX_LEN,
    CORPUS_WORD_MIN_LEN,
    CORPUS_ZIPF_EXPONENT,
)

MB = 1_000_000
_LETTERS = np.frombuffer(string.ascii_lowercase.encode(), dtype=np.uint8)
_RECORD = np.dtype([("counter", "<i4"), ("level", "<i4"), ("signal", "<f8")])


def _vocabulary(rng: np.random.Generator) -> list[bytes]:
    lengths = rng.integers(CORPUS_WORD_MIN_LEN, CORPUS_WORD_MAX_LEN + 1, CORPUS_VOCABULARY)
    return [bytes(rng.choice(_LETTERS, int(n))) for n in lengths]


def _text(rng: np.random.Generator, size: int) -> bytes:
    """Words drawn with Zipf frequencies, space separated: like prose, logs or source code."""
    words = _vocabulary(rng)
    ranks = np.arange(1, len(words) + 1, dtype=np.float64)
    weights = ranks**-CORPUS_ZIPF_EXPONENT
    mean_len = float(np.dot(weights, [len(w) + 1 for w in words]) / weights.sum())
    out = bytearray()
    while len(out) < size:
        count = int((size - len(out)) / mean_len) + 1
        picks = rng.choice(len(words), size=count, p=weights / weights.sum())
        out += b" ".join(words[i] for i in picks) + b"\n"
    return bytes(out[:size])


def _binary(rng: np.random.Generator, size: int) -> bytes:
    """Fixed-size records with a counter, a slowly varying level and a smooth noisy signal:
    like tables, game assets or uncompressed sensor/audio data."""
    count = size // CORPUS_RECORD_BYTES + 1
    records = np.zeros(count, dtype=_RECORD)
    records["counter"] = np.arange(count, dtype=np.int32)
    records["level"] = np.cumsum(rng.integers(-2, 2 + 1, count), dtype=np.int64).astype(np.int32)
    phase = np.linspace(0.0, count / CORPUS_VOCABULARY, count)
    records["signal"] = np.round(
        np.sin(phase) + rng.normal(0.0, 1.0 / CORPUS_VOCABULARY, count), CORPUS_SIGNAL_DECIMALS
    )
    return records.tobytes()[:size]


def build(size_bytes: int, seed: int) -> bytes:
    """The corpus: text, then structured binary, then random bytes (like three files)."""
    if size_bytes <= 0:
        raise ValueError(f"corpus size must be positive, got {size_bytes}")
    rng = np.random.Generator(np.random.PCG64(seed))
    text_size = size_bytes * CORPUS_TEXT_SHARE_PCT // 100
    binary_size = size_bytes * CORPUS_BINARY_SHARE_PCT // 100
    random_size = size_bytes - text_size - binary_size
    return _text(rng, text_size) + _binary(rng, binary_size) + rng.bytes(random_size)


def digest(data: bytes) -> str:
    """Short SHA-256 of the corpus, recorded so runs can prove they compressed the same bytes."""
    return hashlib.sha256(data).hexdigest()[:16]
