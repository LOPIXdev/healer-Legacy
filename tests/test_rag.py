import json
import math
import shutil
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfReader, PdfWriter

import config
from rag.corpus import load_manifest
from rag.filter import format_rag_context
from rag.ingest import CHROMA_BATCH, _split_page, ingest_all
from rag.local_embedding import DIMENSIONS, embed_text, embed_texts
from rag.retriever import retrieve
from rag.store import active_revisions, open_index, reset_index


MOON = "Ayın evreleri yörüngede nasıl değişir?"
FOLLOW_UP = "Peki döngü neden tekrar eder?"
ECLIPSE = "Güneş tutulmasında gölge nereye düşer?"
PACKAGED = json.loads(config.CORPUS_MANIFEST.read_text(encoding="utf-8"))
SOURCES = {entry["document_id"]: entry for entry in PACKAGED["documents"]}


class TextTests(unittest.TestCase):
    def test_short_page_and_oversized_page_with_overlap(self):
        self.assertEqual(list(_split_page("  Kısa   eğitim metni.  ")), ["Kısa eğitim metni."])
        original = "abcçdeğ" * 630
        chunks = list(_split_page(original))
        self.assertEqual(chunks[0][-175:], chunks[1][:175])
        self.assertEqual(chunks[0] + "".join(chunk[175:] for chunk in chunks[1:]), original)
        self.assertTrue(all(len(chunk) <= 1750 for chunk in chunks))

    def test_shorter_than_or_equal_to_overlap_cut_advances(self):
        for separator_at in (40, 173):
            with self.subTest(separator_at=separator_at):
                text = "A" * separator_at + "\n\n" + "B" * 2600
                chunks = list(_split_page(text))
                self.assertEqual(len(chunks), 2)
                self.assertEqual(len(chunks[0]), 1750)
                self.assertEqual(chunks[0] + chunks[1][175:], text)
        with self.assertRaises(ValueError):
            list(_split_page("örnek", chunk_chars=20, overlap_chars=20))

    def test_embedding_is_deterministic_normalized_and_text_dependent(self):
        moon = embed_text("AYIN EVRELERİ")
        self.assertEqual(moon, embed_text("ayın evreleri"))
        self.assertNotEqual(moon, embed_text("buharlaşma yoğunlaşma"))
        self.assertEqual(len(moon), DIMENSIONS)
        self.assertAlmostEqual(math.hypot(*moon), 1)


class RagTests(unittest.TestCase):
    def setUp(self):
        parent = config.RUNTIME_DIR / "tests"
        parent.mkdir(parents=True, exist_ok=True)
        scratch = tempfile.TemporaryDirectory(dir=parent, ignore_cleanup_errors=True)
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.index = self.root / "index"
        self.manifest = self.root / "corpus" / "manifest.json"
        self.manifest.parent.mkdir()
        for operation in ("socket.socket.connect", "socket.socket.connect_ex", "socket.getaddrinfo"):
            guard = patch(operation, side_effect=AssertionError("Unexpected network attempt"))
            mocked = guard.start()
            self.addCleanup(guard.stop)
            self.addCleanup(mocked.assert_not_called)

    def write_manifest(self, *entries):
        content = dict(PACKAGED, documents=list(entries))
        self.manifest.write_text(json.dumps(content), encoding="utf-8")

    def copy_document(self, doc_id, target):
        entry = dict(SOURCES[doc_id], file=target)
        destination = self.manifest.parent / target
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(config.CORPUS_MANIFEST.parent / SOURCES[doc_id]["file"], destination)
        return entry

    def test_empty_store_and_failed_retrieval_are_distinct(self):
        self.assertEqual(retrieve(MOON, index_path=self.index).status, "empty")
        with patch("rag.retriever.open_index", side_effect=RuntimeError("synthetic failure")):
            self.assertEqual(retrieve(MOON, index_path=self.index).status, "error")

    def test_changed_document_replaces_old_passages(self):
        doc = self.copy_document("ayin-evreleri", "current.pdf")
        self.write_manifest(doc)
        self.assertEqual(ingest_all(self.index, self.manifest).chunks, 2)
        before = retrieve(FOLLOW_UP, index_path=self.index, top_k=1).chunks[0]
        replacement = config.CORPUS_MANIFEST.parent / SOURCES["golge-ve-tutulmalar"]["file"]
        shutil.copyfile(replacement, self.manifest.parent / doc["file"])
        self.assertEqual(ingest_all(self.index, self.manifest).chunks, 1)
        self.assertEqual(retrieve(FOLLOW_UP, index_path=self.index).status, "no_match")
        after = retrieve(ECLIPSE, index_path=self.index, top_k=1).chunks[0]
        self.assertEqual(after["document_id"], before["document_id"])
        self.assertNotEqual(after["chunk_id"], before["chunk_id"])
        with open_index(self.index) as (collection, catalog):
            self.assertEqual(collection.count(), 1)
            self.assertEqual(list(active_revisions(catalog)), [doc["document_id"]])

    def test_duplicate_basenames_and_repeat_indexing(self):
        self.write_manifest(
            self.copy_document("ayin-evreleri", "astronomi/bulten.pdf"),
            self.copy_document("su-dongusu", "ekoloji/bulten.pdf"),
        )
        result = ingest_all(self.index, self.manifest)
        self.assertEqual((result.indexed, result.chunks, result.failures), (2, 4, ()))
        with open_index(self.index) as (collection, _):
            ids = set(collection.get(include=[])["ids"])
        with patch("rag.ingest.embed_texts", side_effect=AssertionError("Re-embedded unchanged PDF")):
            repeated = ingest_all(self.index, self.manifest)
        self.assertEqual((repeated.unchanged, repeated.chunks, repeated.failures), (2, 0, ()))
        with open_index(self.index) as (collection, _):
            self.assertEqual(len(ids), 4)
            self.assertEqual(set(collection.get(include=[])["ids"]), ids)

    def test_partial_embedding_failure_remains_inactive_and_retries(self):
        self.write_manifest(self.copy_document("ayin-evreleri", "current.pdf"))
        counts = []
        with open_index(self.index) as (collection, catalog):
            def fail_second_batch(texts):
                counts.append(collection.count())
                if counts[-1]:
                    raise RuntimeError("synthetic embedding failure")
                return embed_texts(texts)

            with (
                patch("rag.ingest.CHROMA_BATCH", 1),
                patch("rag.ingest.embed_texts", side_effect=fail_second_batch),
                patch("rag.ingest.open_index", return_value=nullcontext((collection, catalog))),
            ):
                failed = ingest_all(self.index, self.manifest)
            self.assertEqual(counts, [0, 1])
            self.assertEqual(collection.count(), 0)
        self.assertEqual(failed.indexed, 0)
        self.assertEqual(failed.failures, (("ayin-evreleri", "RuntimeError"),))
        self.assertEqual(retrieve(MOON, index_path=self.index).status, "empty")

        recovered = ingest_all(self.index, self.manifest)
        self.assertEqual((recovered.indexed, recovered.chunks, recovered.failures), (1, 2, ()))
        self.assertEqual(retrieve(MOON, index_path=self.index).chunks[0]["page"], 1)

    def test_failed_new_revision_leaves_no_stale_evidence(self):
        doc = self.copy_document("ayin-evreleri", "current.pdf")
        self.write_manifest(doc)
        ingest_all(self.index, self.manifest)
        self.write_manifest(dict(doc, version="2"))
        with patch("rag.ingest.embed_texts", side_effect=RuntimeError("test")):
            self.assertEqual(len(ingest_all(self.index, self.manifest).failures), 1)
        self.assertEqual(retrieve(MOON, index_path=self.index).status, "empty")
        with open_index(self.index) as (collection, catalog):
            self.assertFalse(active_revisions(catalog))
            self.assertEqual(collection.count(), 0)

    def test_eligibility_applies_before_candidate_limit(self):
        ingest_all(self.index)
        with open_index(self.index) as (collection, catalog):
            revision = active_revisions(catalog)["ayin-evreleri"]
            template = {"document_id": "ayin-evreleri", "revision": revision, "title": "Test kaynağı", "page": 1}
            ineligible = dict(template, eligible=False, category="astronomi")
            unknown_category = dict(template, eligible=True, category="tanımsız")
            missing_eligibility = dict(template, category="astronomi")
            poisons = [ineligible, unknown_category, missing_eligibility] * 3
            collection.upsert(
                ids=[f"fixture-{i}" for i in range(len(poisons))],
                documents=[MOON] * len(poisons),
                embeddings=[embed_text(MOON)] * len(poisons),
                metadatas=poisons,
            )
        result = retrieve(MOON, index_path=self.index, top_k=1)
        self.assertEqual(result.status, "found")
        self.assertEqual(result.chunks[0]["title"], "Ayın Evreleri")
        self.assertFalse(result.chunks[0]["chunk_id"].startswith("fixture-"))
        self.assertEqual(retrieve(MOON, index_path=self.index, category="ekoloji").status, "no_match")
        scoped = retrieve(FOLLOW_UP, index_path=self.index, document_id="su-dongusu")
        self.assertEqual([chunk["document_id"] for chunk in scoped.chunks], ["su-dongusu"])

    def test_actual_sources_provenance_context_and_weak_evidence(self):
        result = ingest_all(self.index)
        self.assertEqual((result.indexed, result.chunks, result.failures), (3, 5, ()))
        initial = retrieve(MOON, index_path=self.index)
        self.assertEqual(initial.status, "found")
        self.assertEqual((initial.chunks[0]["document_id"], initial.chunks[0]["page"]), ("ayin-evreleri", 1))
        generic = retrieve(FOLLOW_UP, index_path=self.index)
        self.assertEqual(generic.chunks[0]["document_id"], "su-dongusu")
        contextual = retrieve(FOLLOW_UP, index_path=self.index, topic="astronomi", previous_question=MOON)
        top = contextual.chunks[0]
        self.assertEqual((top["document_id"], top["page"]), ("ayin-evreleri", 2))
        self.assertEqual(len(top["chunk_id"]), 64)
        self.assertAlmostEqual(top["adjusted_score"] - top["score"], 0.06)
        self.assertIn("[Kaynak 1: Ayın Evreleri | sayfa 2", format_rag_context(contextual.chunks))
        self.assertIn("29,5", top["text"])
        source_filter = retrieve(FOLLOW_UP, index_path=self.index, category="ekoloji")
        self.assertEqual({chunk["category"] for chunk in source_filter.chunks}, {"ekoloji"})
        for question in ("Satürn halkaları neden görünür?", "Güneş paneli kaç watt üretir?"):
            with self.subTest(question=question):
                self.assertEqual(
                    retrieve(question, index_path=self.index, topic="astronomi", previous_question=MOON).status,
                    "no_match",
                )

    def test_manifest_has_authorized_pdf_text_and_rejects_escape(self):
        docs = load_manifest(config.CORPUS_MANIFEST)
        pages = 0
        for doc in docs:
            self.assertEqual(doc.metadata["rights"], "CC0-1.0")
            self.assertEqual(doc.metadata["language"], "tr")
            reader = PdfReader(doc.path)
            self.assertEqual(reader.metadata.author, "HEALER L1")
            for page in reader.pages:
                self.assertIn(doc.metadata["title"], page.extract_text())
                pages += 1
        self.assertEqual(pages, 5)
        self.write_manifest(dict(SOURCES["ayin-evreleri"], file="../prohibited-fixture.pdf"))
        with self.assertRaises(ValueError):
            load_manifest(self.manifest)
        with self.assertRaises(ValueError):
            config.resolve_index_path("../prohibited-index")

    def test_manifest_revocation_skips_file_and_removes_index_entries(self):
        doc = self.copy_document("ayin-evreleri", "current.pdf")
        self.write_manifest(doc)
        self.assertEqual(ingest_all(self.index, self.manifest).indexed, 1)
        self.write_manifest(dict(doc, eligible=False))
        with patch("rag.ingest.ingest_file") as should_not_ingest:
            results = ingest_all(self.index, self.manifest)
            should_not_ingest.assert_not_called()
        self.assertEqual((results.indexed, results.failures), (0, ()))
        self.assertEqual(retrieve(MOON, index_path=self.index).status, "empty")
        with open_index(self.index) as (collection, _):
            self.assertEqual(collection.count(), 0)

    def test_reset_only_empties_selected_index(self):
        other = self.root / "other-index"
        ingest_all(self.index)
        ingest_all(other)
        reset_index(self.index)
        self.assertEqual(retrieve(MOON, index_path=self.index).status, "empty")
        self.assertEqual(retrieve(MOON, index_path=other).status, "found")
        self.assertEqual(ingest_all(self.index).indexed, 3)

    def test_persistent_chroma_batches_use_explicit_vectors(self):
        doc = self.copy_document("ayin-evreleri", "batch.pdf")
        self.write_manifest(doc)
        fixture_path = self.manifest.parent / doc["file"]
        reader = PdfReader(fixture_path)
        writer = PdfWriter()
        for _ in range(CHROMA_BATCH + 2):
            writer.add_page(reader.pages[0])
        writer.write(fixture_path)

        with open_index(self.index) as (collection, catalog):
            with (
                patch.object(collection, "upsert", wraps=collection.upsert) as upsert,
                patch("rag.ingest.open_index", return_value=nullcontext((collection, catalog))),
            ):
                result = ingest_all(self.index, self.manifest)
            self.assertEqual(collection.count(), CHROMA_BATCH + 2)
        self.assertEqual(result.chunks, CHROMA_BATCH + 2)
        self.assertEqual([len(call.kwargs["embeddings"]) for call in upsert.call_args_list], [CHROMA_BATCH, 2])


if __name__ == "__main__":
    unittest.main()
