# -*- coding: utf-8 -*-
"""
~/healer/data/books/MAIN altındaki tüm PDF'leri okur,
chunk'lara böler, Gemini embedding ile ChromaDB'ye yükler.

Bellek dostu tasarım:
- PDF sayfa sayfa okunur, tamamı RAM'e yüklenmez
- Embedding tek chunk'lık batch'lerle yapılır
- ChromaDB'ye 50'lik batch'lerle yazılır
- Her PDF sonrası gc.collect() çağrılır
- İlerleme ingest_progress.json'a kaydedilir; yarıda kalırsa kaldığı yerden devam eder

Kullanım:
    cd ~/healer && source venv/bin/activate
    python -m rag.ingest
"""

import gc
import hashlib
import json
import logging
import os
import re
import sys
import time
from pathlib import Path
from typing import Generator, List, Tuple

import chromadb
from pypdf import PdfReader

from rag.embedder import embed_texts_sync

# ---------------------------------------------------------------------------
# Yapılandırma
# ---------------------------------------------------------------------------

BOOKS_DIR       = Path(__file__).resolve().parent.parent / "data" / "books" / "MAIN"
DB_DIR          = Path(__file__).resolve().parent.parent / "data" / "db" / "chroma"
PROGRESS_FILE   = Path(__file__).resolve().parent.parent / "data" / "db" / "ingest_progress.json"
COLLECTION_NAME = "healer_books"

CHUNK_CHARS     = 1750   # ~500 token
OVERLAP_CHARS   = 175    # ~50 token

CHROMA_BATCH    = 50     # ChromaDB'ye kaç chunk'lık paketler halinde yazılsın
EMBED_DELAY     = 0.3    # embedding istekleri arası bekleme (rate limit)

# ---------------------------------------------------------------------------
# Kategori metadata eşlemesi
# risk_level: "safe" | "caution" | "avoid_in_crisis"
# ---------------------------------------------------------------------------

CATEGORY_METADATA: dict[str, dict] = {
    "TOPIC_A":    {"retrieval_style": "RETRIEVAL",             "risk_level": "safe",            "use_case": "category-specific retrieval"},
    "TOPIC_C":   {"retrieval_style": "GENERAL",             "risk_level": "safe",            "use_case": "topic management"},
    "TOPIC_F":     {"retrieval_style": "GENERAL",             "risk_level": "safe",            "use_case": "TOPIC_F"},
    "TOPIC_B":     {"retrieval_style": "education", "risk_level": "avoid_in_crisis", "use_case": "general education"},
    "TOPIC_G":     {"retrieval_style": "education", "risk_level": "avoid_in_crisis", "use_case": "TOPIC_G education"},
    "Gecmis": {"retrieval_style": "education", "risk_level": "caution",         "use_case": "historical context"},
    "PersonalDevelopment":  {"retrieval_style": "GENERAL",             "risk_level": "caution",         "use_case": "personal development"},
    "genel":  {"retrieval_style": "GENERAL",             "risk_level": "safe",            "use_case": "general guidance"},
}

_DEFAULT_META = {"retrieval_style": "GENERAL", "risk_level": "safe", "use_case": "general"}

# ---------------------------------------------------------------------------
# Loglama
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(message)s",
    datefmt="%H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# İlerleme kaydı
# ---------------------------------------------------------------------------

def _load_progress() -> set:
    """Daha önce başarıyla işlenmiş PDF path'lerini döndür."""
    if PROGRESS_FILE.exists():
        try:
            data = json.loads(PROGRESS_FILE.read_text(encoding="utf-8"))
            return set(data.get("completed", []))
        except Exception:
            return set()
    return set()


def _save_progress(completed: set) -> None:
    PROGRESS_FILE.parent.mkdir(parents=True, exist_ok=True)
    PROGRESS_FILE.write_text(
        json.dumps({"completed": sorted(completed)}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


# ---------------------------------------------------------------------------
# ChromaDB
# ---------------------------------------------------------------------------

def _get_collection() -> chromadb.Collection:
    DB_DIR.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(DB_DIR))
    return client.get_or_create_collection(
        name=COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},
    )


# ---------------------------------------------------------------------------
# PDF — sayfa sayfa okuma (generator, tüm metni RAM'e yükleme)
# ---------------------------------------------------------------------------

def _iter_pages(path: Path) -> Generator[str, None, None]:
    """Her sayfanın metnini teker teker yield eder."""
    reader = PdfReader(str(path))
    for page in reader.pages:
        text = page.extract_text() or ""
        if text.strip():
            yield text
        del text


# ---------------------------------------------------------------------------
# Chunking — sayfa akışından chunk üret (generator)
# ---------------------------------------------------------------------------

def _iter_chunks(path: Path) -> Generator[str, None, None]:
    """
    Sayfaları akışlı okuyup chunk'lara böler.
    Chunk'ları teker teker yield eder — tüm metin bellekte birikmez.
    """
    buffer = ""

    for page_text in _iter_pages(path):
        # Boşlukları normalize et
        page_text = re.sub(r"[ \t]+", " ", page_text)
        page_text = re.sub(r"\n{3,}", "\n\n", page_text)
        buffer += " " + page_text
        del page_text

        # Buffer'da yeterince metin birikmişse chunk'la
        while len(buffer) >= CHUNK_CHARS:
            end = CHUNK_CHARS

            # Kelime sınırında kes
            for sep in ("\n\n", "\n", " "):
                pos = buffer.rfind(sep, 0, end)
                if pos > 0:
                    end = pos + len(sep)
                    break

            chunk = buffer[:end].strip()
            if chunk:
                yield chunk

            # Overlap: bir sonraki chunk önceki bitimiyle örtüşsün
            buffer = buffer[end - OVERLAP_CHARS:]

    # Kalan buffer'ı bitir
    buffer = buffer.strip()
    if buffer:
        yield buffer


# ---------------------------------------------------------------------------
# ID üretimi
# ---------------------------------------------------------------------------

def _chunk_id(book_stem: str, index: int) -> str:
    return hashlib.md5(f"{book_stem}::{index}".encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Tek dosya işleme — bellek dostu
# ---------------------------------------------------------------------------

def ingest_file(path: Path, category: str, collection: chromadb.Collection) -> Tuple[int, int]:
    """
    Bir PDF'yi sayfa sayfa okur, chunk'ları teker teker embed eder,
    50'lik batch'ler halinde ChromaDB'ye yazar.
    Dönüş: (yeni_eklenen, atlanılan)
    """
    book_stem = path.stem
    added_total   = 0
    skipped_total = 0

    # Yazılmayı bekleyen batch
    batch_ids:   List[str]        = []
    batch_docs:  List[str]        = []
    batch_embs:  List[List[float]] = []
    batch_metas: List[dict]       = []

    def _flush_batch() -> None:
        nonlocal added_total
        if not batch_ids:
            return
        collection.add(
            ids=batch_ids,
            documents=batch_docs,
            embeddings=batch_embs,
            metadatas=batch_metas,
        )
        added_total += len(batch_ids)
        batch_ids.clear()
        batch_docs.clear()
        batch_embs.clear()
        batch_metas.clear()

    chunk_index = 0
    for chunk in _iter_chunks(path):
        doc_id = _chunk_id(book_stem, chunk_index)

        # Zaten yüklüyse atla
        if collection.get(ids=[doc_id])["ids"]:
            skipped_total += 1
            chunk_index += 1
            continue

        # Tek chunk embed et
        try:
            embedding = embed_texts_sync([chunk])[0]
        except Exception as exc:
            logger.warning("    [EMBED HATA] chunk %d atlandı: %s", chunk_index, type(exc).__name__)
            chunk_index += 1
            time.sleep(1.0)
            continue

        batch_ids.append(doc_id)
        batch_docs.append(chunk)
        batch_embs.append(embedding)
        extra = CATEGORY_METADATA.get(category, _DEFAULT_META)
        batch_metas.append({
            "source":        path.name,
            "book":          book_stem,
            "category":      category,
            "chunk":         chunk_index,
            "retrieval_style": extra["retrieval_style"],
            "risk_level":    extra["risk_level"],
            "use_case":      extra["use_case"],
        })

        del chunk, embedding

        chunk_index += 1

        if chunk_index % 10 == 0:
            logger.info("    ... %d chunk işlendi", chunk_index)

        # Batch dolunca yaz ve temizle
        if len(batch_ids) >= CHROMA_BATCH:
            _flush_batch()

        time.sleep(EMBED_DELAY)

    # Kalan batch'i yaz
    _flush_batch()

    # Belleği temizle
    gc.collect()

    return added_total, skipped_total


# ---------------------------------------------------------------------------
# Tüm kitapları tara
# ---------------------------------------------------------------------------

def ingest_all() -> None:
    if not BOOKS_DIR.exists():
        logger.error("Kitap dizini bulunamadı: %s", BOOKS_DIR)
        sys.exit(1)

    # PDF listesi
    pdf_files: List[Tuple[Path, str]] = []
    for item in sorted(BOOKS_DIR.rglob("*.pdf")):
        category = item.parent.name if item.parent != BOOKS_DIR else "genel"
        pdf_files.append((item, category))

    if not pdf_files:
        logger.warning("Hiç PDF bulunamadı: %s", BOOKS_DIR)
        return

    completed = _load_progress()
    remaining = [(p, c) for p, c in pdf_files if str(p) not in completed]

    logger.info("=" * 60)
    logger.info("HEALER Ingest")
    logger.info("Toplam: %d PDF  |  Tamamlanan: %d  |  Bekleyen: %d",
                len(pdf_files), len(completed), len(remaining))
    logger.info("ChromaDB: %s", DB_DIR)
    logger.info("=" * 60)

    if not remaining:
        logger.info("Tüm PDF'ler zaten yüklü.")
        return

    collection = _get_collection()
    grand_new  = 0
    grand_skip = 0

    for idx, (pdf_path, category) in enumerate(remaining, 1):
        logger.info(
            "\n[%d/%d] %s  (kategori: %s)",
            idx, len(remaining), pdf_path.name, category,
        )

        try:
            added, skipped = ingest_file(pdf_path, category, collection)
        except Exception as exc:
            logger.error("  [KRITIK HATA] %s — %s", pdf_path.name, type(exc).__name__)
            gc.collect()
            continue

        grand_new  += added
        grand_skip += skipped
        logger.info("  [TAMAM] +%d yeni  |  %d zaten vardı", added, skipped)

        # İlerlemeyi kaydet
        completed.add(str(pdf_path))
        _save_progress(completed)
        logger.info("  [KAYIT] İlerleme kaydedildi.")

        gc.collect()

    logger.info("\n" + "=" * 60)
    logger.info("BITTI — %d yeni chunk eklendi, %d atlandı.", grand_new, grand_skip)
    logger.info("=" * 60)


# ---------------------------------------------------------------------------
# Doğrudan çalıştırma
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    try:
        from dotenv import load_dotenv
        load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    except ImportError:
        pass

    ingest_all()
