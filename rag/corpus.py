"""Eğitim kaynaklarının izin listesi ve sürüm kaydı."""

import json
import re
from dataclasses import dataclass
from pathlib import Path

import config
from rag.local_embedding import DIMENSIONS, MODE


@dataclass(frozen=True)
class Document:
    path: Path
    metadata: dict

    @property
    def id(self) -> str:
        return self.metadata["document_id"]


def load_manifest(path: Path) -> list[Document]:
    path = path.resolve()
    allowed_roots = (config.CORPUS_MANIFEST.parent, config.RUNTIME_DIR)
    if not any(root in path.parents for root in allowed_roots):
        raise ValueError("Kaynak manifesti eğitim dizininde olmalı.")

    manifest = json.loads(path.read_text(encoding="utf-8"))
    if (
        manifest.get("schema_version") != 1
        or manifest.get("embedding_mode") != MODE
        or manifest.get("embedding_dimensions") != DIMENSIONS
    ):
        raise ValueError("Manifest dizin sözleşmesiyle uyumlu değil.")

    documents = {}
    source_paths = set()
    required = ("document_id", "title", "author", "origin", "rights", "language", "category", "version")
    for entry in manifest["documents"]:
        if any(not isinstance(entry.get(key), str) or not entry[key].strip() for key in required):
            raise ValueError("Kaynak üstverisi eksik.")
        document_id = entry["document_id"]
        if (
            not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", document_id)
            or document_id in documents
            or entry["language"] != "tr"
            or entry["category"] not in config.CATEGORY_KEYWORDS
            or type(entry.get("eligible")) is not bool
        ):
            raise ValueError("Kaynak kimliği, kategorisi veya izni geçersiz.")
        source_path = (path.parent / entry["file"]).resolve()
        if (
            path.parent not in source_path.parents
            or source_path.suffix.lower() != ".pdf"
            or source_path in source_paths
        ):
            raise ValueError("Kaynak PDF yolu geçersiz.")
        source_paths.add(source_path)
        metadata = {key: entry[key] for key in required}
        metadata.update(eligible=entry["eligible"], source=source_path.relative_to(path.parent).as_posix())
        documents[document_id] = Document(source_path, metadata)
    return list(documents.values())
