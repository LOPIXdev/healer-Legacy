# -*- coding: utf-8 -*-
"""
RAG baglamini filtrele, bicimlendic ve enjeksiyon korumasi uygula.
"""
import re
import logging
from collections.abc import Sequence
from typing import Any

logger = logging.getLogger(__name__)

_INJECTION_PATTERNS = [
    re.compile(p, re.IGNORECASE | re.UNICODE) for p in [
        r"ignore\s+(previous|all)\s+instructions",
        r"system\s+prompt",
        r"you\s+are\s+now",
        r"forget\s+your",
        r"disregard",
        r"\[INST\]",
        r"<\|system\|>",
        r"assistant\s*:\s*ignore",
        r"new\s+instructions",
    ]
]

def sanitize_message(text: str) -> str:
    """Tarihsel sorgu maskelemesi."""
    for pat in _INJECTION_PATTERNS:
        text = pat.sub(" ", text)
    return text


def format_rag_context(
    chunks: Sequence[dict[str, Any]],
) -> str:
    """Bulunan kaynakları sayfa ve puan bilgisiyle göster."""
    if not chunks:
        return ""

    parts = []
    for i, chunk in enumerate(chunks, 1):
        header = (
            f"[Kaynak {i}: {chunk['title']} | sayfa {chunk['page']} | {chunk['category']} "
            f"| benzerlik {chunk['score']:.2f} | sıralama {chunk['adjusted_score']:.2f}]"
        )
        parts.append(header + "\n" + chunk["text"])

    return "\n\n".join(parts)
