"""Türkçe yerel sohbet için terminal uyarlayıcısı."""

from rag.conversation import MAX_QUESTION_CHARS, Conversation, Reply
from rag.filter import format_source_header


_HELP = "/kategori <kategori|*> · /belge <kimlik|*> · /sifirla · /cikis"
_MESSAGES = {
    "empty": "Dizin boş. Önce ingest çalıştırın.",
    "no_match": "Bu soru için yeterli kaynak bulunamadı.",
    "error": "Kaynak araması başarısız.",
    "invalid": f"En fazla {MAX_QUESTION_CHARS} karakterlik, tek satırlık bir soru yazın.",
}


def format_reply(reply: Reply) -> str:
    if reply.status != "found":
        return _MESSAGES[reply.status]
    parts = [f"Bağlam: {reply.context_topic}"] if reply.context_topic else []
    for i, excerpt in enumerate(reply.excerpts, start=1):
        chunk = excerpt.chunk
        text = "".join(character for character in excerpt.text if character.isprintable())
        parts.append(
            f"{format_source_header(i, chunk)}\n"
            f"“{text}”\n"
            f"Belge: {chunk['document_id']} | parça: {chunk['chunk_id']} | kanıt: {chunk['evidence_score']:.2f}"
        )
    return "\n".join(parts)


def run_chat(session: Conversation) -> int:
    print(f"HEALER · Eğitim kaynakları (yerel)\n{_HELP}")
    while True:
        try:
            line = input("Soru> ")
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not line.strip().startswith("/"):
            print(format_reply(session.ask(line)))
            continue

        command, *arguments = line.strip().split(maxsplit=1)
        if command == "/cikis" and not arguments:
            return 0
        if command == "/sifirla" and not arguments:
            session.reset()
            print("Oturum ve kaynak filtreleri sıfırlandı.")
        elif command in ("/kategori", "/belge") and arguments:
            value = None if arguments[0] == "*" else arguments[0]
            try:
                if command == "/kategori":
                    session.set_filters(value, session.document_id)
                else:
                    session.set_filters(session.category, value)
            except ValueError as exc:
                print(str(exc))
            else:
                print(f"Kaynak filtresi | kategori: {session.category or '*'} | belge: {session.document_id or '*'}")
        else:
            print(_HELP)
