# HEALER L1 local RAG

The demo retrieves passages from three original Turkish education PDFs about astronomy and ecology. It prints each passage with its title, page, category, cosine similarity and adjusted ranking score. The embeddings are deterministic lexical demonstration vectors. Queries and prior questions stay in the local process.

## Run from the release directory

Use Python 3.12. The dependency lock was verified on Windows x64. Package installation requires access to the package index or a local wheel source. Once installed, ingestion and retrieval run offline.

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip --cache-dir .runtime/pip install --only-binary=:all: -r requirements.txt
.\.venv\Scripts\python.exe -X utf8 -m rag ingest
.\.venv\Scripts\python.exe -X utf8 -m rag query "Ayın evreleri yörüngede nasıl değişir?"
.\.venv\Scripts\python.exe -X utf8 -m rag query "Peki döngü neden tekrar eder?" --konu astronomi --onceki-soru "Ayın evreleri yörüngede nasıl değişir?"
.\.venv\Scripts\python.exe -X utf8 -m rag query "Peki döngü neden tekrar eder?" --kategori ekoloji
.\.venv\Scripts\python.exe -X utf8 -m rag reset
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
~~~

The default path is .runtime/chroma. To keep a separate index, put --index .runtime/acceptance before the subcommand on each call. Reset clears the selected logical index through the same catalog and collection. It does not securely erase storage media. A second ingest should report three unchanged documents and zero new passages.

## Corpus and index contract

- [Corpus manifest](../corpus/manifest.json) is the ingestion allowlist. It declares document identities, titles, file paths, authorship, origin, rights, language, category, version and explicit eligibility. Use only newly authored synthetic or explicitly authorized educational sources. Run ingestion after a manifest change to activate the new state.
- PDF extraction keeps 1-based page numbers. Each page is split into passages of at most 1,750 characters with up to 175 characters of overlap. IDs incorporate the document ID, revision, page and chunk ordinal. Revisions include the PDF digest, its metadata and the index contract.
- The persistent Chroma collection healer_egitim_l1 uses cosine distance with 1,024-dimensional tr-token-hash-v1 embeddings. Both document and query vectors come from the same Turkish lexical hashing adapter. Write batches contain up to 50 passages.
- The local SQLite catalog serializes access and activates a document revision after all its batches succeed. Previous or partial revisions become ineligible and are pruned after activation. A failed file can be retried by running ingest again. The CLI prints its document ID and failure type.
- Chroma filters on the active revisions, known categories and explicit eligibility before selecting vector candidates. The retriever requires at least one shared lexical term and a question-only cosine score of 0.16 or higher. The threshold was exercised with the example follow-up and with unrelated questions both with and without overlapping vocabulary. It is calibrated only for this small corpus. A matching context category adds a 0.06 ranking boost after evidence checks.
- V0.5 provenance is recorded in the [historical dependency manifest](../requirements-v0.5.txt). The original Gemini adapter is an inactive optional reference. The default CLI uses no API key or model SDK and has Chroma telemetry disabled. The historical Telegram and memory workflows are outside the CLI.
