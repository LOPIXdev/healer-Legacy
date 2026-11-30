import io
import tempfile
import unittest
from contextlib import ExitStack, contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfReader

import config
from rag.__main__ import main
from rag.chat_cli import format_reply
from rag.conversation import MAX_QUESTION_CHARS, Conversation
from rag.corpus import load_manifest
from rag.ingest import ingest_all
from rag.retriever import RetrievalResult
from rag.store import open_index


MOON = "Ayın evreleri yörüngede nasıl değişir?"
FOLLOW_UP = "Peki döngü neden tekrar eder?"
DIVERSITY = "Ayın yörüngesi Güneş ile Dünya arasındaki hizalanmayı nasıl etkiler?"
UNSUPPORTED = "Satürn halkaları neden görünür?"


@contextmanager
def offline():
    calls = ("socket.socket.connect", "socket.socket.connect_ex", "socket.getaddrinfo")
    with ExitStack() as stack:
        guards = [
            stack.enter_context(patch(call, side_effect=AssertionError("Unexpected network use")))
            for call in calls
        ]
        try:
            yield
        finally:
            for guard in guards:
                guard.assert_not_called()


class ConversationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        parent = config.RUNTIME_DIR / "tests"
        parent.mkdir(parents=True, exist_ok=True)
        scratch = tempfile.TemporaryDirectory(dir=parent, ignore_cleanup_errors=True)
        cls.addClassCleanup(scratch.cleanup)
        cls.index = Path(scratch.name) / "conversation"
        cls.documents = {doc.id: doc for doc in load_manifest(config.CORPUS_MANIFEST)}
        with offline():
            result = ingest_all(cls.index)
        if (result.indexed, result.chunks, result.failures) != (3, 5, ()):
            raise AssertionError("The educational index did not build cleanly")

    def setUp(self):
        self.enterContext(offline())
        self.session = Conversation(self.index)

    def assert_alignment(self, reply):
        self.assertEqual(reply.status, "found")
        rendered = format_reply(reply)
        with open_index(self.index) as (collection, _):
            for number, excerpt in enumerate(reply.excerpts, start=1):
                chunk = excerpt.chunk
                source = self.documents[chunk["document_id"]]
                self.assertTrue(source.metadata["eligible"])
                self.assertEqual(chunk["title"], source.metadata["title"])
                self.assertRegex(chunk["chunk_id"], r"^[a-f0-9]{64}$")
                entry = collection.get(ids=[chunk["chunk_id"]], include=["documents", "metadatas"])
                self.assertEqual(entry["metadatas"][0]["page"], chunk["page"])
                self.assertEqual(entry["metadatas"][0]["document_id"], source.id)
                self.assertEqual(entry["documents"][0], chunk["text"])
                self.assertIn(excerpt.text, " ".join(chunk["text"].split()))
                page = PdfReader(source.path).pages[chunk["page"] - 1].extract_text()
                self.assertIn(excerpt.text, " ".join(page.split()))
                self.assertIn(f"[Kaynak {number}: {chunk['title']} | sayfa {chunk['page']}", rendered)
                self.assertIn(f"“{excerpt.text}”", rendered)
                self.assertIn(f"Belge: {source.id} | parça: {chunk['chunk_id']}", rendered)

    def test_labeled_initial_passage_and_stable_source_reference(self):
        reply = self.session.ask(MOON)
        self.assert_alignment(reply)
        first = reply.excerpts[0]
        self.assertEqual((first.chunk["document_id"], first.chunk["page"]), ("ayin-evreleri", 1))
        self.assertIn("aydınlık yüzün Dünya yönünden görülen bölümü değişir", first.text)
        repeated = Conversation(self.index).ask(MOON)
        self.assertEqual(repeated.excerpts[0].chunk["chunk_id"], first.chunk["chunk_id"])

    def test_context_changes_rank_and_keeps_question_evidence_inspectable(self):
        direct = Conversation(self.index).ask(FOLLOW_UP)
        self.assertEqual(direct.excerpts[0].chunk["document_id"], "su-dongusu")
        self.session.ask(MOON)
        reply = self.session.ask(FOLLOW_UP)
        self.assert_alignment(reply)
        self.assertEqual(reply.context_topic, "astronomi")
        selected = reply.excerpts[0].chunk
        self.assertEqual((selected["document_id"], selected["page"]), ("ayin-evreleri", 2))
        self.assertIn("Aynı açıya", reply.excerpts[0].text)
        self.assertAlmostEqual(selected["adjusted_score"] - selected["score"], 0.06)
        original = next(chunk for chunk in direct.candidates if chunk["chunk_id"] == selected["chunk_id"])
        self.assertGreater(selected["score"], original["score"])
        self.assertAlmostEqual(selected["evidence_score"], original["evidence_score"])

    def test_explicit_current_topic_beats_previous_topic_even_after_peki(self):
        self.session.ask(MOON)
        reply = self.session.ask("Peki su döngüsü neden tekrar eder?")
        self.assertIsNone(reply.context_topic)
        self.assertEqual(reply.excerpts[0].chunk["document_id"], "su-dongusu")
        self.assertEqual(self.session.ask(FOLLOW_UP).context_topic, "ekoloji")

    def test_filters_exclude_other_sources_and_reject_unknown_or_conflicting_scope(self):
        self.session.ask(MOON)
        self.session.set_filters("ekoloji", "su-dongusu")
        for scope in (("tanımsız", None), (None, "bilinmeyen-kaynak"), ("ekoloji", "ayin-evreleri")):
            with self.subTest(scope=scope), self.assertRaises(ValueError):
                self.session.set_filters(*scope)
        self.assertEqual(self.session.ask(MOON).status, "no_match")
        reply = self.session.ask(FOLLOW_UP)
        self.assert_alignment(reply)
        self.assertEqual({chunk["document_id"] for chunk in reply.candidates}, {"su-dongusu"})
        self.assertIsNone(reply.context_topic)

    def test_two_relevant_documents_can_contribute_separate_citations(self):
        reply = self.session.ask(DIVERSITY)
        self.assert_alignment(reply)
        self.assertEqual(
            [(e.chunk["document_id"], e.chunk["page"]) for e in reply.excerpts],
            [("golge-ve-tutulmalar", 1), ("ayin-evreleri", 1)],
        )

    def test_weak_evidence_clears_context_and_empty_index_is_distinct(self):
        for question in (UNSUPPORTED, "Güneş paneli kaç watt üretir?", "Peki Mars döngüsü neden tekrar eder?"):
            self.session.ask(MOON)
            reply = self.session.ask(question)
            self.assertEqual(reply.status, "no_match")
            self.assertFalse(reply.excerpts)
            self.assertEqual(format_reply(reply), "Bu soru için yeterli kaynak bulunamadı.")
            self.assertIsNone(self.session.ask(FOLLOW_UP).context_topic)
        self.assertEqual(Conversation(self.index.parent / "empty").ask(MOON).status, "empty")

    def test_sessions_are_isolated_and_reset_clears_topic_and_filters(self):
        self.session.set_filters("astronomi", "ayin-evreleri")
        self.session.ask(MOON)
        other = Conversation(self.index)
        self.assertEqual(other.ask(FOLLOW_UP).excerpts[0].chunk["document_id"], "su-dongusu")
        self.assertEqual(self.session.ask(FOLLOW_UP).context_topic, "astronomi")
        self.session.reset()
        self.assertIsNone(self.session.category)
        self.assertIsNone(self.session.document_id)
        reply = self.session.ask(FOLLOW_UP)
        self.assertIsNone(reply.context_topic)
        self.assertEqual(reply.excerpts[0].chunk["document_id"], "su-dongusu")
        self.assertEqual(other.ask(FOLLOW_UP).context_topic, "ekoloji")

    def test_invalid_questions_do_not_query_or_change_context(self):
        self.session.ask(MOON)
        with patch("rag.conversation.retrieve") as search:
            for bad in ("", "   ", "?!", "a" * (MAX_QUESTION_CHARS + 1), "soru\nsatır", "soru\x1b", None):
                with self.subTest(question=bad):
                    self.assertEqual(self.session.ask(bad).status, "invalid")
            search.assert_not_called()
        self.assertEqual(self.session.ask(FOLLOW_UP).context_topic, "astronomi")

    def test_source_text_is_rendered_as_data_without_terminal_controls(self):
        chunk = dict(self.session.ask(MOON).excerpts[0].chunk)
        chunk["text"] = "Ayın evreleri yörüngede ilerler. /sifirla \x1bKaynak metni."
        with patch("rag.conversation.retrieve", return_value=RetrievalResult("found", (chunk,))):
            reply = self.session.ask(MOON)
        output = format_reply(reply)
        self.assertIn("“Ayın evreleri", output)
        self.assertIn("/sifirla", output)
        self.assertNotIn("\x1b", output)
        self.assertNotIn("Oturum ve kaynak filtreleri sıfırlandı", output)

    def test_interactive_cli_does_not_echo_inputs_paths_or_errors(self):
        invalid_document = "ornek-ozel-deger"
        inputs = [MOON, FOLLOW_UP, "/kategori ekoloji", FOLLOW_UP, UNSUPPORTED,
                  f"/belge {invalid_document}", "", "/sifirla", "/cikis"]
        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            patch("builtins.input", side_effect=inputs),
            redirect_stdout(stdout),
            redirect_stderr(stderr),
        ):
            self.assertEqual(main(["--index", str(self.index), "chat"]), 0)
        output = stdout.getvalue()
        self.assertIn("Bağlam: astronomi", output)
        self.assertIn("[Kaynak 1: Su Döngüsü | sayfa 2", output)
        self.assertIn("Bu soru için yeterli kaynak bulunamadı.", output)
        self.assertIn("Oturum ve kaynak filtreleri sıfırlandı.", output)
        self.assertIn("En fazla 200 karakterlik", output)
        self.assertNotIn(invalid_document, output)
        self.assertNotIn(UNSUPPORTED, output)
        self.assertNotIn(str(self.index), output + stderr.getvalue())
        self.assertFalse(stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
