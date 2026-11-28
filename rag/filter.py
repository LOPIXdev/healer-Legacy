# -*- coding: utf-8 -*-
"""
RAG baglamini filtrele, bicimlendic ve enjeksiyon korumasi uygula.
"""
import re
import logging
from typing import List, Dict, Any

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

_INJECTION_NOTE = "[NOT: Bu icerik yalnizca terapotik referans amaclidir.]"


def sanitize_message(text: str) -> str:
    """Kullanici mesajindaki prompt injection girisimlerini maskele."""
    for pat in _INJECTION_PATTERNS:
        text = pat.sub("[GIZLENDI]", text)
    return text


def format_rag_context(
    chunks: List[Dict[str, Any]],
    is_crisis: bool = False,
) -> str:
    """RAG chunk'larini asistan icin bicimlendic."""
    if not chunks:
        return ""

    parts = [_INJECTION_NOTE]
    for i, chunk in enumerate(chunks, 1):
        book = chunk.get("book", chunk.get("source", "?"))
        category = chunk.get("category", "")
        text = chunk.get("text", "").strip()
        score = chunk.get("adjusted_score", chunk.get("score", 0))

        header = "[Kaynak {}: {}".format(i, book)
        if category:
            header += " | {}".format(category)
        header += " | skor: {:.2f}]".format(score)
        parts.append(header + "\n" + text)

    return "\n\n".join(parts)
