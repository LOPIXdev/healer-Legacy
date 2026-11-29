"""Eğitim PDF'lerini sayfa sayfa parçalayıp yerel Chroma dizinine ekler."""

import hashlib
import json
import re
from dataclasses import dataclass
from itertools import batched
from pathlib import Path
from typing import BinaryIO, Iterator

from pypdf import PdfReader

import config
from rag.corpus import Document, load_manifest
from rag.local_embedding import embed_texts
from rag.store import CONTRACT, active_revisions, open_index, prune_inactive


CHROMA_BATCH = 50


@dataclass(frozen=True)
class IngestResult:
    indexed: int
    unchanged: int
    chunks: int
    failures: tuple[tuple[str, str], ...]


def _iter_pages(stream: BinaryIO) -> Iterator[tuple[int, str]]:
    for page_number, page in enumerate(PdfReader(stream).pages, start=1):
        text = page.extract_text() or ""
        if text.strip():
            yield page_number, text


def _split_page(
    text: str,
    chunk_chars: int = config.CHUNK_CHARS,
    overlap_chars: int = config.OVERLAP_CHARS,
) -> Iterator[str]:
    if not 0 <= overlap_chars < chunk_chars:
        raise ValueError("Parça boyutu ve örtüşme geçersiz.")
    text = re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", text)).strip()
    start = 0
    while start < len(text):
        end = min(start + chunk_chars, len(text))
        if end < len(text):
            for sep in ("\n\n", "\n", " "):
                position = text.rfind(sep, start + overlap_chars, end)
                if position != -1:
                    end = position + len(sep)
                    break
        chunk = text[start:end].strip()
        if chunk:
            yield chunk
        if end == len(text):
            break
        start = end - overlap_chars


def _iter_chunks(stream: BinaryIO) -> Iterator[tuple[int, int, str]]:
    for page, text in _iter_pages(stream):
        for ordinal, chunk in enumerate(_split_page(text), start=1):
            yield page, ordinal, chunk


def _revision(document: Document, pdf_digest: str) -> str:
    fingerprint = json.dumps([document.metadata, pdf_digest, CONTRACT], sort_keys=True)
    return hashlib.sha256(fingerprint.encode()).hexdigest()


def _chunk_id(document_id: str, revision: str, page: int, ordinal: int) -> str:
    return hashlib.sha256(f"{document_id}:{revision}:{page}:{ordinal}".encode()).hexdigest()


def ingest_file(stream: BinaryIO, document: Document, revision: str, collection) -> int:
    """Write batches for one revision. Activation follows the final successful batch."""
    count = 0
    for batch in batched(_iter_chunks(stream), CHROMA_BATCH):
        texts = [text for _, _, text in batch]
        collection.upsert(
            ids=[_chunk_id(document.id, revision, page, ordinal) for page, ordinal, _ in batch],
            documents=texts,
            embeddings=embed_texts(texts),
            metadatas=[
                dict(document.metadata, revision=revision, page=page, chunk=ordinal)
                for page, ordinal, _ in batch
            ],
        )
        count += len(batch)
    if not count:
        raise ValueError("PDF'de çıkarılabilir metin bulunamadı.")
    return count


def ingest_all(
    index_path: str | Path = config.CHROMA_PATH,
    manifest_path: Path = config.CORPUS_MANIFEST,
) -> IngestResult:
    documents = load_manifest(manifest_path)
    indexed = unchanged = chunks = 0
    failures = []
    with open_index(index_path) as (collection, catalog):
        previous = active_revisions(catalog)
        catalog.execute("DELETE FROM active_document")
        for document in documents:
            if not document.metadata["eligible"]:
                continue
            try:
                with document.path.open("rb") as stream:
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
                    revision = _revision(document, digest)
                    if previous.get(document.id) == revision:
                        unchanged += 1
                    else:
                        stream.seek(0)
                        added = ingest_file(stream, document, revision, collection)
                        stream.seek(0)
                        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                            raise ValueError("İndeksleme sırasında PDF değişti.")
                        chunks += added
                        indexed += 1
            except Exception as exc:
                failures.append((document.id, type(exc).__name__))
                continue
            catalog.execute(
                "INSERT INTO active_document (document_id, revision) VALUES (?, ?)",
                (document.id, revision),
            )
        # Rows are queryable only after activation commits. Pruning is retryable.
        catalog.commit()
        catalog.execute("BEGIN IMMEDIATE")
        prune_inactive(collection, catalog)
    return IngestResult(indexed, unchanged, chunks, tuple(failures))


if __name__ == "__main__":
    from rag.__main__ import main

    raise SystemExit(main(["ingest"]))
