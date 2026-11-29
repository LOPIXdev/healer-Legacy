"""Yerel Chroma koleksiyonu ve tamamlanan belge sürümleri."""

import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

import chromadb
from chromadb.config import Settings

import config
from rag.local_embedding import DIMENSIONS, MODE


COLLECTION_NAME = "healer_egitim_l1"
CONTRACT = {
    "schema_version": 1,
    "embedding_mode": MODE,
    "embedding_dimensions": DIMENSIONS,
    "chunk_chars": config.CHUNK_CHARS,
    "overlap_chars": config.OVERLAP_CHARS,
    "distance": "cosine",
}


@contextmanager
def open_index(path: str | Path):
    path = config.resolve_index_path(path)
    path.mkdir(parents=True, exist_ok=True)
    catalog_path = path / "catalog.sqlite3"
    vectors_path = path / "vectors"
    sqlite_path = vectors_path / "chroma.sqlite3"
    if any(candidate.resolve() != candidate for candidate in (catalog_path, vectors_path, sqlite_path)):
        raise ValueError("Dizin dosyaları doğrudan çalışma dizininde olmalı.")

    # The catalog lock serializes readers, ingestion and reset for this index.
    with closing(sqlite3.connect(catalog_path, timeout=30)) as catalog, catalog:
        catalog.execute("BEGIN IMMEDIATE")
        catalog.execute(
            "CREATE TABLE IF NOT EXISTS active_document "
            "(document_id TEXT PRIMARY KEY, revision TEXT NOT NULL)"
        )
        client = chromadb.PersistentClient(
            path=str(vectors_path),
            settings=Settings(
                chroma_api_impl="chromadb.api.rust.RustBindingsAPI",
                anonymized_telemetry=False,
                chroma_otel_granularity="none",
            ),
        )
        collection = client.get_or_create_collection(
            name=COLLECTION_NAME,
            configuration={"hnsw": {"space": "cosine"}},
            metadata=CONTRACT,
            embedding_function=None,
        )
        if collection.metadata != CONTRACT:
            raise ValueError("Dizin sözleşmesi uyuşmuyor. Yeni bir dizin seçin.")
        yield collection, catalog


def active_revisions(catalog) -> dict[str, str]:
    return dict(catalog.execute("SELECT document_id, revision FROM active_document"))


def prune_inactive(collection, catalog) -> None:
    active = active_revisions(catalog)
    entries = collection.get(include=["metadatas"])
    stale = [
        chunk_id for chunk_id, metadata in zip(entries["ids"], entries["metadatas"], strict=True)
        if not metadata or not metadata.get("revision")
        or active.get(metadata.get("document_id")) != metadata["revision"]
    ]
    for start in range(0, len(stale), 50):
        collection.delete(ids=stale[start:start + 50])


def reset_index(path: str | Path = config.CHROMA_PATH) -> None:
    with open_index(path) as (collection, catalog):
        catalog.execute("DELETE FROM active_document")
        catalog.commit()
        catalog.execute("BEGIN IMMEDIATE")
        prune_inactive(collection, catalog)
