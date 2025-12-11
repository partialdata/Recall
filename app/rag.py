from typing import List, Tuple

import numpy as np

from app.embeddings import EmbeddingProvider, get_embedder


def chunk_texts(texts: List[str], max_chars: int = 400) -> List[str]:
    """Naive chunker that splits long strings into ~max_chars segments."""
    chunks: List[str] = []
    for text in texts:
        cleaned = (text or "").strip()
        if not cleaned:
            continue
        start = 0
        while start < len(cleaned):
            end = min(len(cleaned), start + max_chars)
            chunks.append(cleaned[start:end])
            start = end
    return chunks


def embed_texts(embedder: EmbeddingProvider, texts: List[str]) -> List[List[float]]:
    if not texts:
        return []
    return embedder.embed(texts)


def cosine_similarity(a: List[float], b: List[float]) -> float:
    va = np.array(a)
    vb = np.array(b)
    denom = np.linalg.norm(va) * np.linalg.norm(vb)
    if denom == 0:
        return 0.0
    return float(np.dot(va, vb) / denom)


def top_k_similar(
    query_vec: List[float], vectors: List[List[float]], k: int = 3
) -> List[Tuple[int, float]]:
    scored = []
    for idx, vec in enumerate(vectors):
        scored.append((idx, cosine_similarity(query_vec, vec)))
    scored.sort(key=lambda x: x[1], reverse=True)
    return scored[:k]


def default_embedder() -> EmbeddingProvider:
    return get_embedder()
