"""Türkçe sözcüklere dayalı, çevrimdışı gösterim vektörleri."""

import hashlib
import math
import re
import unicodedata


MODE = "tr-token-hash-v1"
DIMENSIONS = 1024
_STOP_WORDS = frozenset(
    "acaba ama ancak bir bu cok daha de da diye eder etmek en fakat gibi hem ile icin ise "
    "mi mu nasil ne neden nedir neler o olan olarak olur onun peki sey su ve veya ya yani "
    "yapilir yeni var hangi onun bunlar kisaca zaman nedir midir".split()
) - {"su"}


def evidence_terms(text: str) -> set[str]:
    """Use short lexical roots so common Turkish inflections can match."""
    normalized = unicodedata.normalize("NFKD", text.casefold().replace("ı", "i"))
    unaccented = "".join(char for char in normalized if not unicodedata.combining(char))
    return {
        word[:5] for word in re.findall(r"[a-z0-9]+", unaccented)
        if (len(word) >= 3 or word == "su") and word not in _STOP_WORDS
    }


def embed_text(text: str) -> list[float]:
    vector = [0.0] * DIMENSIONS
    for term in sorted(evidence_terms(text)):
        digest = hashlib.blake2b(term.encode(), digest_size=8).digest()
        index = int.from_bytes(digest[:4], "little") % DIMENSIONS
        vector[index] += 1.0 if digest[4] & 1 else -1.0
    norm = math.sqrt(sum(value * value for value in vector))
    return [value / norm for value in vector] if norm else vector


def embed_texts(texts: list[str]) -> list[list[float]]:
    return [embed_text(text) for text in texts]
