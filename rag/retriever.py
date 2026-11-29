"""Bağlama göre sorgu zenginleştirme ve kaynakları yeniden sıralama."""

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import config
from rag.filter import sanitize_message
from rag.local_embedding import embed_text, evidence_terms
from rag.store import active_revisions, open_index


TOP_K = 5
_FETCH_MULTIPLIER = 4
_CATEGORY_BOOST = 0.06
_MIN_EVIDENCE = 0.16


@dataclass(frozen=True)
class RetrievalResult:
    status: Literal["found", "empty", "no_match", "error"]
    chunks: tuple[dict, ...] = ()


def build_rag_query(message: str, topic: str | None = None, previous_question: str = "") -> str:
    """Use the current question, bounded prior context and a topic vocabulary."""
    parts = [sanitize_message(message).strip()[:200]]
    if previous_question:
        parts.append(sanitize_message(previous_question).strip()[:160])
    if topic:
        parts.append(config.CATEGORY_KEYWORDS[topic])
    return " ".join(parts)


def _rerank(chunks: list[dict], topic: str | None, top_k: int) -> tuple[dict, ...]:
    for chunk in chunks:
        boost = _CATEGORY_BOOST if chunk["category"] == topic else 0.0
        chunk["adjusted_score"] = chunk["score"] + boost
    chunks.sort(key=lambda chunk: (-chunk["adjusted_score"], chunk["chunk_id"]))
    return tuple(chunks[:top_k])


def retrieve(
    message: str,
    *,
    index_path: str | Path = config.CHROMA_PATH,
    topic: str | None = None,
    previous_question: str = "",
    category: str | None = None,
    document_id: str | None = None,
    top_k: int = TOP_K,
) -> RetrievalResult:
    if top_k < 1 or any(
        value is not None and value not in config.CATEGORY_KEYWORDS for value in (topic, category)
    ):
        raise ValueError("Kaynak sayısı veya kategori geçersiz.")

    try:
        with open_index(index_path) as (collection, catalog):
            active = active_revisions(catalog)
            count = collection.count()
            if not active:
                return RetrievalResult("empty")
            if not count:
                return RetrievalResult("error")

            revisions = [rev for doc_id, rev in active.items() if not document_id or doc_id == document_id]
            clean_question = sanitize_message(message).strip()[:200]
            terms = evidence_terms(clean_question)
            if not revisions or not terms:
                return RetrievalResult("no_match")

            query = build_rag_query(message, topic, previous_question)
            raw_question = embed_text(clean_question)
            result = collection.query(
                query_embeddings=[embed_text(query)],
                n_results=min(top_k * _FETCH_MULTIPLIER, count),
                where={"$and": [
                    {"eligible": {"$eq": True}},
                    {"category": {"$in": [category] if category else list(config.CATEGORY_KEYWORDS)}},
                    {"revision": {"$in": revisions}},
                ]},
                include=["documents", "metadatas", "distances", "embeddings"],
            )

        chunks = []
        for chunk_id, passage, metadata, distance, vector in zip(
            result["ids"][0],
            result["documents"][0],
            result["metadatas"][0],
            result["distances"][0],
            result["embeddings"][0],
            strict=True,
        ):
            if (
                not metadata
                or metadata.get("eligible") is not True
                or metadata.get("revision") not in revisions
                or active.get(metadata.get("document_id")) != metadata["revision"]
                or metadata.get("category") not in config.CATEGORY_KEYWORDS
                or (category and metadata["category"] != category)
                or type(metadata.get("page")) is not int
                or metadata["page"] < 1
                or not metadata.get("title")
                or not passage
                or not (terms & evidence_terms(passage))
            ):
                continue
            evidence_score = math.fsum(a * float(b) for a, b in zip(raw_question, vector, strict=True))
            if not math.isfinite(evidence_score) or not math.isfinite(distance) or evidence_score < _MIN_EVIDENCE:
                continue
            chunks.append(dict(
                metadata,
                chunk_id=chunk_id,
                text=passage,
                score=1.0 - distance,
                evidence_score=evidence_score,
            ))
        if chunks:
            return RetrievalResult("found", _rerank(chunks, topic, top_k))
        return RetrievalResult("no_match")
    except Exception:
        # Keep runtime failures distinct without emitting query text or backend payloads.
        return RetrievalResult("error")
