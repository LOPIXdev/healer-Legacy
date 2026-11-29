from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
RUNTIME_DIR = BASE_DIR / ".runtime"
CHROMA_PATH = RUNTIME_DIR / "chroma"
CORPUS_MANIFEST = BASE_DIR / "corpus" / "manifest.json"

# Retained for the inactive V0.5 session modules.
DB_PATH = RUNTIME_DIR / "healer.sqlite"
SESSION_MAX_MESSAGES = 40

CHUNK_CHARS = 1750
OVERLAP_CHARS = 175
CATEGORY_KEYWORDS = {
    "astronomi": "gök gözlem yörünge Ay Güneş",
    "ekoloji": "su çevre döngü yağış",
}


def resolve_index_path(path: str | Path) -> Path:
    resolved = (BASE_DIR / path).resolve()
    if RUNTIME_DIR not in resolved.parents:
        raise ValueError("Dizin, .runtime/ altında olmalı.")
    return resolved
