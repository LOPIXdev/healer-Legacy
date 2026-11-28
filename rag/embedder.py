# -*- coding: utf-8 -*-
"""
Google Gemini embedding-001 ile metin embedding'i.
"""
import asyncio
import logging
import os
from typing import List

import google.genai as genai

logger = logging.getLogger(__name__)

EMBEDDING_MODEL = "models/gemini-embedding-001"

_client: genai.Client | None = None


def _get_client() -> genai.Client:
    global _client
    if _client is None:
        api_key = os.environ.get("GEMINI_API_KEY", "")
        if not api_key:
            raise EnvironmentError("GEMINI_API_KEY ortam değişkeni tanımlı değil.")
        _client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
    return _client


def embed_texts_sync(texts: List[str]) -> List[List[float]]:
    client = _get_client()
    response = client.models.embed_content(
        model=EMBEDDING_MODEL,
        contents=texts,
    )
    return [e.values for e in response.embeddings]


async def embed_texts(texts: List[str]) -> List[List[float]]:
    return await asyncio.to_thread(embed_texts_sync, texts)


async def embed_query(query: str) -> List[float]:
    results = await embed_texts([query])
    return results[0]
