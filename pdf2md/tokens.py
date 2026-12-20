"""Token counting. Uses tiktoken (o200k_base) when its vocabulary is available
offline, otherwise falls back to a character-based estimate.

Counts are a proxy: every LLM vendor has its own tokenizer, but relative
savings (PDF vs Markdown) carry over well between tokenizers.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# Claude: each PDF page is also sent as an image of at most 1,568 visual tokens
# (platform.claude.com/docs/en/build-with-claude/pdf-support, "Estimate your costs").
PDF_IMAGE_TOKENS_PER_PAGE = 1568

_encoder = None
_mode = None


def _asset_dir() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "assets" / "tiktoken"


def _load():
    global _encoder, _mode
    if _mode is not None:
        return
    cache = _asset_dir()
    if cache.is_dir() and "TIKTOKEN_CACHE_DIR" not in os.environ:
        os.environ["TIKTOKEN_CACHE_DIR"] = str(cache)
    try:
        import tiktoken

        _encoder = tiktoken.get_encoding("o200k_base")
        _mode = "tiktoken o200k"
    except Exception:
        _encoder = None
        _mode = "estimado (chars/4)"


def count(text: str) -> int:
    _load()
    if not text:
        return 0
    if _encoder is not None:
        return len(_encoder.encode(text, disallowed_special=()))
    return max(1, round(len(text) / 4))


def mode() -> str:
    _load()
    return _mode
