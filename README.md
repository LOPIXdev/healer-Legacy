<p align="center">
  <img src="https://github.com/user-attachments/assets/ee32386d-db1a-43c4-b429-b5be253e2c19" width="150" alt="HEALER character logo" />
</p>

# HEALER — From Conversational AI to Verifiable Document Retrieval

> **Retrieving a source is not the same as grounding an answer in that source.**

HEALER started as a personal conversational companion designed to help organize everyday thoughts, talk through daily challenges, and draw context from books without forcing every interaction into a rigid search query. Building its multi-model routing and RAG pipeline exposed a fundamental engineering gap—**a fluent response and a populated vector store do not prove that an answer actually came from a specific passage.**

I later recovered the core retrieval pipeline as a self-contained, offline **Python + ChromaDB** educational prototype with a completely separate, shareable corpus, deterministic lexical embeddings, and page-level quotation tests.

## The Story: Why Fluent Answers Were Not Enough

### 1. Deployment Reality & Multi-Model Routing (April–May 2026)

Unlike my earlier prompt-driven agents, HEALER ran as a standalone Python service on a Linux VPS with `python-telegram-bot`, SQLite session persistence, ChromaDB, and role-specific Gemini models (classifier, formulator, responder).

Getting the pipeline working in real conditions quickly separated **service health** from **pipeline correctness**:

* **Environment & Contract Friction:** Migrating from Windows to Linux broke assumptions around virtual environments, `ChromaDB` / `NumPy 2.0` compatibility, `HTTPX` signatures, and removed Python 3.12 async APIs. Starting the service did not guarantee the message path worked.
* **Routing Authority:** A low-cost classifier with narrow context initially held too much routing authority. Moving to a `confirmed_intent` decision in the formulator—and making document retrieval optional so everyday conversation was not forced into irrelevant citations—made the architecture cleaner, but raised a harder question: *how do you prove when a source was actually used?*

### 2. Retrieved ≠ Grounded

The project's most important technical finding was a **provenance gap**. Four distinct events were being conflated:

1. **Retrieved:** A candidate chunk came back from vector search.
2. **Eligible / Ranked:** The chunk passed metadata filtering and reranking.
3. **Presented:** The chunk was actually placed into the model's prompt context.
4. **Grounded / Cited:** The final answer was verifiably supported by that exact passage.

Because response-level source traces were not stored, asking *"which sources did you use?"* could trigger a fresh search or a model guess rather than inspecting the evidence behind the previous reply.

<p align="center">
  <img src="https://github.com/user-attachments/assets/481e81c7-e67a-4e2d-95f6-0ca895ad7d44" width="280" alt="Historical HEALER Telegram interaction showing book references" />
</p>
<p align="center">
  <sub><em>Historical Telegram interaction (May 2026) — exploring source-aware conversation before rebuilding provenance as a verifiable offline contract.</em></sub>
</p>

### 3. Honest Recovery: A Narrower, Inspectable RAG Core (Late 2026)

Instead of redeploying the original messaging bot or carrying over historical application data, I recovered HEALER's document ingestion and retrieval mechanics as an **offline educational demonstrator** built on three newly created Turkish educational PDFs (*Ayın Evreleri*, *Gölge ve Tutulmalar*, *Su Döngüsü*).

## Architecture Comparison

```text
[Historical Conversational Track · April–May 2026]
Telegram ──> Classifier ──> Formulator (confirmed_intent) ──> Optional ChromaDB RAG ──> Responder ──> SQLite Session
                                                              (provider embeddings; no response-level source trace)

[Recovered Offline Educational Track · Late 2026]
3 Educational PDFs + Manifest ──> Page Extraction & Stable Passage IDs ──> Local Lexical Embedding (1024D)
                                                                                    │
                                                                                    ▼
Turkish CLI (Query / Chat) ──> Short Topic Context + Category Filter ──> Persistent ChromaDB
                                                                                    │
                                                                                    ▼
                                                            Extractive Quotation + Title + Page + Passage ID + Score
```

## What the Recovered Prototype Demonstrates

* **Repeatable Ingestion:** Indexes three newly created Turkish educational PDFs into five page-addressed passages; re-running ingestion on the same corpus adds `0` new passages.
* **Offline Reproducibility:** Uses a deterministic `1,024`-dimensional local lexical embedding (`tr-token-hash-v1`)—no external API keys or model calls required during the demo.
* **Context-Aware Ranking & Explicit Filtering:** A follow-up question inherits short topic context, while an explicit `/kategori` filter switches the eligible source scope.
* **Verifiable Extractive Attribution:** The chat interface quotes the eligible passage directly alongside its document title, page number, stable passage ID, and retrieval/ranking scores, separating empty indexes, weak evidence, and retrieval failures.
* **Lifecycle Separation:** `/sifirla` clears short conversation context without touching the persistent vector index (`reset`).

## Try the Local Demonstrator

Validated on **Python 3.12.10** (`ChromaDB 1.0.20`, `NumPy 1.26.4`, `pypdf 6.10.2`). From the recovered `portfolio-release` directory:

```powershell
py -3.12 -m venv .venv
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install --only-binary=:all: -r requirements.txt
& $python -m pip check
& $python -X utf8 -m rag --index .runtime/l2-demo ingest
& $python -X utf8 -m rag --index .runtime/l2-demo chat
```

Run through the educational walkthrough inside the CLI:

```text
Ayın evreleri yörüngede nasıl değişir?
Peki döngü neden tekrar eder?
/kategori ekoloji
Peki döngü neden tekrar eder?
/sifirla
/cikis
```

**What you will observe:**
1. The first question retrieves ***Ayın Evreleri*, page 1**.
2. The ambiguous follow-up (*"Peki döngü neden tekrar eder?"*) uses the active astronomy topic to retrieve ***Ayın Evreleri*, page 2**.
3. Applying `/kategori ekoloji` and asking the exact same follow-up switches the eligible source to ***Su Döngüsü*, page 2**.
4. `/sifirla` clears the conversation topic and filters without wiping the index.

*(Final recovery recorded **24 passing combined automated tests**—covering duplicate filenames, changed/repeated indexing, retry after injected batch-write failure, quotation alignment against both ChromaDB and the source PDF page, contextual ranking, filter exclusion, and session isolation.)*

## Scope, Limitations & My Role

* **Educational demonstrator, not a clinical or advisory service:** This repository is a technical RAG and source-attribution prototype using synthetic educational PDFs. It is not a medical, psychological, or professional advisory tool, and it does not fine-tune or train any language model.
* **Lexical vs. neural trade-off:** `tr-token-hash-v1` prioritizes deterministic offline reproducibility over broad semantic paraphrase matching, and the chat path is intentionally extractive rather than generative.
* **AI-assisted engineering:** I defined the interaction goals, diagnosed deployment and routing issues, directed AI coding tools across implementation and recovery, and manually verified the final offline workflow.
