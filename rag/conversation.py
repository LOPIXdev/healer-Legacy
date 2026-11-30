"""Oturum bağlamıyla eğitim kaynaklarından yerel alıntılar seçer."""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import config
from rag.corpus import load_manifest
from rag.filter import sanitize_message
from rag.local_embedding import evidence_terms
from rag.retriever import retrieve


MAX_QUESTION_CHARS = 200
_ANCHOR_CHARS = 160
_MAX_QUOTE_CHARS = 320
_SHORT_QUERY_TERMS = 3
_FOLLOW_UP = re.compile(r"^(?:peki|ya|bu|bunu|bunun|bunlar|orada|öyleyse)\b", re.IGNORECASE)
_LINKED = ("bu yüzden ", "bu nedenle ", "bunun sonucunda ", "böylece ")


@dataclass(frozen=True)
class Excerpt:
    text: str
    chunk: dict


@dataclass(frozen=True)
class Reply:
    status: Literal["found", "empty", "no_match", "error", "invalid"]
    excerpts: tuple[Excerpt, ...] = ()
    candidates: tuple[dict, ...] = ()
    context_topic: str | None = None


def _quote(chunk: dict, terms: set[str]) -> str:
    lines = chunk["text"].strip().splitlines()
    if lines and lines[0].strip() == chunk["title"]:
        lines = lines[1:]
        if len(lines) >= 2 and 0 < len(lines[0]) <= 72 and not lines[0].endswith((".", "!", "?")):
            lines = lines[1:]

    sentences = re.split(r"(?<=[.!?])\s+", " ".join(" ".join(lines).split()))
    complete = [sentence.endswith((".", "!", "?")) for sentence in sentences]
    coverage = [
        len(terms & evidence_terms(sentence)) if whole and len(sentence) <= _MAX_QUOTE_CHARS else 0
        for sentence, whole in zip(sentences, complete, strict=True)
    ]
    best = max(range(len(sentences)), key=coverage.__getitem__)
    if not coverage[best]:
        return ""
    quote = sentences[best]
    if quote.lower().startswith(_LINKED) and best > 0 and complete[best - 1]:
        expanded = f"{sentences[best - 1]} {quote}"
    elif len(quote) <= 64 and best + 1 < len(sentences) and complete[best + 1]:
        expanded = f"{quote} {sentences[best + 1]}"
    else:
        return quote
    return expanded if len(expanded) <= _MAX_QUOTE_CHARS else quote


def _supports_context(chunks: tuple[dict, ...], topic: str, terms: set[str]) -> bool:
    # The current question can carry a distinct term favoring a new topic.
    direct_match = terms & evidence_terms(chunks[0]["text"])
    return any(
        chunk["category"] == topic and direct_match <= evidence_terms(chunk["text"])
        for chunk in chunks
    )


def _current_candidates(chunks: tuple[dict, ...], terms: set[str]) -> tuple[dict, ...]:
    if len(terms) > _SHORT_QUERY_TERMS:
        return chunks
    # A single unmatched term in a short question may name a different subject.
    return tuple(chunk for chunk in chunks if terms <= evidence_terms(chunk["text"]))


class Conversation:
    """Only the latest topic and one bounded anchor are kept in this session."""

    def __init__(self, index_path: str | Path = config.CHROMA_PATH) -> None:
        self.index_path = config.resolve_index_path(index_path)
        self._documents = {
            doc.id: doc.metadata["category"]
            for doc in load_manifest(config.CORPUS_MANIFEST) if doc.metadata["eligible"]
        }
        self.reset()

    def reset(self) -> None:
        self.category: str | None = None
        self.document_id: str | None = None
        self._anchor: tuple[str, str] | None = None

    def set_filters(self, category: str | None, document_id: str | None) -> None:
        if category is not None and category not in self._documents.values():
            raise ValueError("Bu kategoriye izin verilmiyor.")
        if document_id is not None:
            if document_id not in self._documents:
                raise ValueError("Bu belgeye izin verilmiyor.")
            if category is not None and self._documents[document_id] != category:
                raise ValueError("Belge seçili kategoriye ait değil.")
        if (category, document_id) != (self.category, self.document_id):
            self._anchor = None
        self.category = category
        self.document_id = document_id

    def ask(self, message: str) -> Reply:
        if (
            not isinstance(message, str)
            or not message.isprintable()
            or len(message) > MAX_QUESTION_CHARS
            or not any(character.isalnum() for character in message)
        ):
            return Reply("invalid")

        question = sanitize_message(message).strip()
        terms = evidence_terms(question)
        scope = dict(index_path=self.index_path, category=self.category, document_id=self.document_id)
        direct = retrieve(question, **scope)
        if direct.status != "found":
            self._anchor = None
            return Reply(direct.status)

        candidates = _current_candidates(direct.chunks, terms)
        if not candidates:
            self._anchor = None
            return Reply("no_match")

        context_topic = None
        if self._anchor and _FOLLOW_UP.match(question):
            topic, previous_question = self._anchor
            if _supports_context(candidates, topic, terms):
                enriched = retrieve(question, topic=topic, previous_question=previous_question, **scope)
                enriched_candidates = _current_candidates(enriched.chunks, terms)
                if enriched_candidates:
                    candidates = enriched_candidates
                    context_topic = topic

        excerpts = []
        seen_documents = set()
        for chunk in candidates:
            if chunk["document_id"] in seen_documents:
                continue
            if excerpts and chunk["category"] != excerpts[0].chunk["category"]:
                continue
            quote = _quote(chunk, terms)
            if quote:
                excerpts.append(Excerpt(quote, chunk))
                seen_documents.add(chunk["document_id"])
                if len(excerpts) == 2:
                    break

        if not excerpts:
            self._anchor = None
            return Reply("no_match", candidates=candidates, context_topic=context_topic)
        category = excerpts[0].chunk["category"]
        if category != context_topic:
            self._anchor = (category, question[:_ANCHOR_CHARS])
        return Reply("found", tuple(excerpts), candidates, context_topic)
