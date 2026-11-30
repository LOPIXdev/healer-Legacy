# HEALER L2 local conversation

HEALER answers Turkish educational questions by quoting the local corpus. Each quote is paired with a title, one-based PDF page, document ID and full passage ID. The footer shows the current-question evidence score. The [Kaynak] header shows the raw similarity for the query actually used and the category-adjusted ranking score.

## Run and reset

From the release directory with the L1 environment installed:

~~~powershell
$healerPython = '.\.venv\Scripts\python.exe'
& $healerPython -X utf8 -m rag --index .runtime/l2-demo ingest
& $healerPython -X utf8 -m rag --index .runtime/l2-demo chat
~~~

In chat, use /kategori astronomi or /kategori ekoloji to narrow the source scope. Use /belge followed by a document ID from the [corpus manifest](../corpus/manifest.json) to select one eligible PDF. The value * clears that filter. /sifirla clears the topic and filters for this session. /cikis ends the session. To clear the index itself after exiting, run:

~~~powershell
& $healerPython -X utf8 -m rag --index .runtime/l2-demo reset
~~~

## Reproduce the walkthrough

After ingestion reports three documents and five passages, enter the text after each Soru> prompt. This transcript was captured from the local CLI against a fresh index with network calls guarded.

~~~text
HEALER · Eğitim kaynakları (yerel)
/kategori <kategori|*> · /belge <kimlik|*> · /sifirla · /cikis
Soru> Ayın evreleri yörüngede nasıl değişir?
[Kaynak 1: Ayın Evreleri | sayfa 1 | astronomi | benzerlik 0.34 | sıralama 0.34]
“Ay Dünya çevresindeki yörüngesinde ilerledikçe, bu aydınlık yüzün Dünya yönünden görülen bölümü değişir.”
Belge: ayin-evreleri | parça: f039190d52572875b006a62dd1583ce2c1eb2ed3b60bb22e7c4c14d2e0dcb6c0 | kanıt: 0.34
Soru> Peki döngü neden tekrar eder?
Bağlam: astronomi
[Kaynak 1: Ayın Evreleri | sayfa 2 | astronomi | benzerlik 0.43 | sıralama 0.49]
“Aynı açıya yeniden ulaşıldığında aynı evre görülür. Bu yüzden evre döngüsü tekrar eder.”
Belge: ayin-evreleri | parça: 04112a4d5d31748c43f4d1a087bcf02be427fed0d5abf556381bd696c56a64a5 | kanıt: 0.23
Soru> /kategori ekoloji
Kaynak filtresi | kategori: ekoloji | belge: *
Soru> Peki döngü neden tekrar eder?
[Kaynak 1: Su Döngüsü | sayfa 2 | ekoloji | benzerlik 0.37 | sıralama 0.37]
“Su döngüsü tekrar eder. Yağışla yere dönen su yeniden buharlaşır ve havaya karışır.”
Belge: su-dongusu | parça: b790d517e59ad448e0c529f9155d95c8f9620d5c19388bd1c35509cde513a6f8 | kanıt: 0.37
Soru> Satürn halkaları neden görünür?
Bu soru için yeterli kaynak bulunamadı.
Soru> /sifirla
Oturum ve kaynak filtreleri sıfırlandı.
Soru> Peki döngü neden tekrar eder?
[Kaynak 1: Su Döngüsü | sayfa 2 | ekoloji | benzerlik 0.37 | sıralama 0.37]
“Su döngüsü tekrar eder. Yağışla yere dönen su yeniden buharlaşır ve havaya karışır.”
Belge: su-dongusu | parça: b790d517e59ad448e0c529f9155d95c8f9620d5c19388bd1c35509cde513a6f8 | kanıt: 0.37
Soru> /cikis
~~~

## Behavior and provenance

- The new conversation adapter keeps a single topic and up to 160 characters of a supporting question in memory per session. A filter change or insufficient evidence clears that context. A follow-up marker such as “Peki” can trigger enrichment if the current query independently finds evidence compatible with the previous topic. For questions of up to three lexical terms, the passage must cover every term. Explicit new subject terms or source filters control the lookup.
- The new chat adapter selects matching sentences from eligible passages and may include an adjacent sentence for context. A second document can contribute a separate quote in the same topic. Displayed quotes preserve the source wording apart from whitespace and terminal control characters. The app creates no chat log or session database.
- PDF extraction, chunking, local embeddings, persistent Chroma, eligibility gates, question-only evidence threshold, and category boosts come from the accepted [L1 pipeline](l1-rag.md). The conversation calls that same retriever. Passage IDs stay stable for the same indexed revision. Replacing the source or changing its revision can change the passage IDs.
- The corpus remains the three L1 educational PDFs. The manifest records their authorship and rights, and the bundled font notice covers embedded font material. The V0.5 bot, clinical safety classifier, profiles, long-term clinical memory, reports, C-LOPAI, and Gemini generation remain historical.
- The lexical model and follow-up rules are tuned to a small corpus and can miss paraphrases or underspecified questions. Conversation scope is educational. Publication still requires full Git-history privacy clearance and verification of rights for the legacy source.
