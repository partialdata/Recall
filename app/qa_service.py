from typing import List, Optional

from app.db import Recall
from app.embeddings import EmbeddingProvider, get_embedder
from app.rag import chunk_texts, embed_texts, top_k_similar


def build_query_hints(
    recall: Recall, question: str, lot_code: Optional[str] = None, best_by: Optional[str] = None
) -> List[str]:
    hints = [
        recall.title or "",
        recall.reason or "",
        recall.actions or "",
        recall.distribution or "",
        " ".join([ev.get("text", "") for ev in recall.evidence]) if recall.evidence else "",
        question,
        lot_code or "",
        best_by or "",
    ]
    return [h for h in hints if h]


def retrieve_chunks(
    recall: Recall,
    question: str,
    lot_code: Optional[str],
    best_by: Optional[str],
    embedder: Optional[EmbeddingProvider] = None,
    top_k: int = 3,
) -> List[dict]:
    embedder = embedder or get_embedder()
    texts = chunk_texts(build_query_hints(recall, question, lot_code, best_by), max_chars=500)
    vectors = embed_texts(embedder, texts)
    query_vec = embed_texts(embedder, [question])[0]
    scored = top_k_similar(query_vec, vectors, k=top_k)
    results = []
    for idx, score in scored:
        results.append(
            {
                "text": texts[idx],
                "score": round(score, 3),
            }
        )
    return results
