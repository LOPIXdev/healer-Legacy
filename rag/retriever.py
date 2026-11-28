# -*- coding: utf-8 -*-
"""
ChromaDB'den semantik arama + category-aware re-ranking.
"""
import logging
from typing import List, Dict, Any

import config

logger = logging.getLogger(__name__)

_EMBEDDING_MODEL = "models/gemini-embedding-001"
_COLLECTION_NAME = "healer_books"
_TOP_K = 5
_FETCH_MULTIPLIER = 4  # top_k * 4 aday getirilir, re-rank edilir
_CRISIS_SKIP = {"avoid_in_crisis"}

# Formulation primary_table -> ChromaDB category eslestirmesi
_TABLE_TO_CATEGORIES = {
    "TOPIC_A": ["TOPIC_A"],
    "TOPIC_F": ["TOPIC_F", "Historical context"],
    "TOPIC_C": ["TOPIC_C"],
    "Genel": ["Belirsizlik", "TOPIC_B", "TOPIC_G", "TOPIC_F", "Historical context", "TOPIC_C"],
}

# Re-ranking boost/penalty faktorleri
_CATEGORY_BOOST = 0.06    # Eslesen kategori chunk'ina bonus
_CATEGORY_PENALTY = 0.05  # Eslesmeyen TOPIC_A chunk'ina penalty (sadece tablo TOPIC_A degilse)

# build_rag_query icin table-based keyword enrichment
_TABLE_KEYWORDS = {
    "TOPIC_A": "TOPIC_A information retrieval contextual matching",
    "TOPIC_F": "TOPIC_F contextual information general knowledge",
    "TOPIC_C": "TOPIC_C learning planning task organization",
    "Genel": "self-esteem confidence acceptance values mindfulness emotional regulation well-being",
}

_chroma_collection = None


def _get_collection():
    global _chroma_collection
    if _chroma_collection is None:
        import chromadb
        from chromadb.config import Settings
        client = chromadb.PersistentClient(
            path=config.CHROMA_PATH,
            settings=Settings(anonymized_telemetry=False),
        )
        _chroma_collection = client.get_or_create_collection(
            name=_COLLECTION_NAME,
            metadata={"hnsw:space": "cosine"},
        )
    return _chroma_collection


def _embed(text: str) -> List[float]:
    import google.genai as genai
    client = genai.Client(api_key=config.GEMINI_API_KEY)
    result = client.models.embed_content(
        model=_EMBEDDING_MODEL,
        contents=text,
    )
    return result.embeddings[0].values


def build_rag_query(
    message: str,
    primary_table: str = "Genel",
    active_pattern: str = "",
    trigger: str = "",
    emotion: str = "",
) -> str:
    """Kullanici mesajini formulasyon baglamiyla zenginlestir."""
    parts = []
    parts.append(message[:200])

    if active_pattern and active_pattern not in ("Klinik olmayan mesaj", "Formulasyon hatasi", ""):
        parts.append(active_pattern)
    if trigger and trigger not in ("yok", "belirsiz", ""):
        parts.append(trigger)
    if emotion and emotion not in ("notr", "merak", ""):
        parts.append(emotion)

    keywords = _TABLE_KEYWORDS.get(primary_table, _TABLE_KEYWORDS["Genel"])
    parts.append(keywords)

    query = " ".join(parts)
    logger.info("RAG query (%d chars)", len(query))
    return query


def _rerank(
    chunks: List[Dict[str, Any]],
    primary_table: str,
    top_k: int,
) -> List[Dict[str, Any]]:
    """Category-aware re-ranking: eslesen kategorileri yukari, eslesmeyen TOPIC_A'yi asagi."""
    preferred_cats = _TABLE_TO_CATEGORIES.get(primary_table, _TABLE_TO_CATEGORIES["Genel"])
    is_topic_a_table = (primary_table == "TOPIC_A")

    for chunk in chunks:
        cat = chunk.get("category", "")
        raw_score = chunk["score"]

        # Eslesen kategoriye boost
        if cat in preferred_cats:
            chunk["adjusted_score"] = raw_score + _CATEGORY_BOOST
        # TOPIC_A chunk'i + tablo TOPIC_A degil -> penalty
        elif cat == "TOPIC_A" and not is_topic_a_table:
            chunk["adjusted_score"] = raw_score - _CATEGORY_PENALTY
        else:
            chunk["adjusted_score"] = raw_score

    # Adjusted score'a gore sirala
    chunks.sort(key=lambda c: c["adjusted_score"], reverse=True)

    # Max 1 TOPIC_A chunk limiti (tablo TOPIC_A degilse)
    if not is_topic_a_table:
        result = []
        topic_a_count = 0
        for chunk in chunks:
            if chunk.get("category") == "TOPIC_A":
                topic_a_count += 1
                if topic_a_count > 1:
                    continue
            result.append(chunk)
            if len(result) >= top_k:
                break
        return result

    return chunks[:top_k]


def retrieve(
    query: str,
    is_crisis: bool = False,
    top_k: int = _TOP_K,
    primary_table: str = "Genel",
) -> List[Dict[str, Any]]:
    """ChromaDB'den ilgili chunk'lari getir ve re-rank et."""
    try:
        col = _get_collection()
        embedding = _embed(query)

        fetch_count = min(top_k * _FETCH_MULTIPLIER, col.count())
        results = col.query(
            query_embeddings=[embedding],
            n_results=fetch_count,
            include=["documents", "metadatas", "distances"],
        )

        candidates = []
        docs = results.get("documents", [[]])[0]
        metas = results.get("metadatas", [[]])[0]
        dists = results.get("distances", [[]])[0]

        for doc, meta, dist in zip(docs, metas, dists):
            risk = meta.get("risk_level", "safe")
            if is_crisis and risk in _CRISIS_SKIP:
                continue
            candidates.append({
                "text": doc,
                "book": meta.get("book", meta.get("source", "?")),
                "source": meta.get("source", "?"),
                "category": meta.get("category", ""),
                "retrieval_style": meta.get("retrieval_style", ""),
                "risk_level": risk,
                "score": 1.0 - dist,
            })

        if not candidates:
            return []

        # Category-aware re-ranking
        ranked = _rerank(candidates, primary_table, top_k)

        logger.info(
            "RAG results (table=%s): %s",
            primary_table,
            [(c["book"], c["category"], f"{c['score']:.3f}", f"{c['adjusted_score']:.3f}") for c in ranked[:5]],
        )

        return ranked

    except Exception as exc:
        logger.error("RAG retrieve error: %s", type(exc).__name__)
        return []
