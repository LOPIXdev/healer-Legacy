"""HEALER yerel eğitim araması."""

import argparse
import sys

import config
from rag.chat_cli import run_chat
from rag.conversation import Conversation
from rag.filter import format_rag_context
from rag.ingest import ingest_all
from rag.retriever import TOP_K, retrieve
from rag.store import reset_index


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", default=config.CHROMA_PATH, help=".runtime/ altındaki yerel Chroma dizini")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("ingest", help="Manifestteki PDF kaynaklarını dizinle")
    commands.add_parser("reset", help="Seçili yerel dizini boşalt")
    commands.add_parser("chat", help="Kaynaklara dayalı yerel eğitim sohbeti")
    query = commands.add_parser("query", help="Eğitim kaynaklarında ara")
    query.add_argument("soru")
    query.add_argument("--konu", choices=config.CATEGORY_KEYWORDS, help="Bağlam kategorisi")
    query.add_argument("--onceki-soru", default="", help="Bu aramada kullanılacak önceki soru")
    query.add_argument("--kategori", choices=config.CATEGORY_KEYWORDS, help="Kaynak kategorisi filtresi")
    query.add_argument("--belge", help="Kaynak belge kimliği filtresi")
    query.add_argument("--top-k", default=TOP_K, type=int)
    args = parser.parse_args(argv)

    try:
        path = config.resolve_index_path(args.index)
        if args.command == "ingest":
            result = ingest_all(path)
            print(
                f"Dizinlenen belge: {result.indexed} | Değişmeyen: {result.unchanged} "
                f"| Yeni parça: {result.chunks} | Başarısız: {len(result.failures)}"
            )
            for doc_id, error_type in result.failures:
                print(f"Dizinlenemedi: {doc_id} ({error_type})", file=sys.stderr)
            return int(bool(result.failures))
        if args.command == "reset":
            reset_index(path)
            print("Yerel dizin boşaltıldı.")
            return 0
        if args.command == "chat":
            return run_chat(Conversation(path))
        result = retrieve(
            args.soru,
            index_path=path,
            topic=args.konu,
            previous_question=args.onceki_soru,
            category=args.kategori,
            document_id=args.belge,
            top_k=args.top_k,
        )
    except Exception as exc:
        print(f"İşlem başarısız ({type(exc).__name__}).", file=sys.stderr)
        return 1

    if result.status == "found":
        print(format_rag_context(result.chunks))
    elif result.status == "empty":
        print("Dizin boş. Önce ingest çalıştırın.")
    elif result.status == "no_match":
        print("Bu soru için yeterli kaynak bulunamadı.")
    else:
        print("Kaynak araması başarısız.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
