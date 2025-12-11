import hashlib
import os
import random
from typing import List

import numpy as np


class EmbeddingProvider:
    def embed(self, texts: List[str]) -> List[List[float]]:
        raise NotImplementedError


class LocalHashEmbedder(EmbeddingProvider):
    """Deterministic pseudo-embeddings for local/offline use."""

    def __init__(self, dim: int = 64) -> None:
        self.dim = dim

    def embed(self, texts: List[str]) -> List[List[float]]:
        vectors: List[List[float]] = []
        for text in texts:
            seed = int(hashlib.sha256(text.encode("utf-8")).hexdigest(), 16) % (2**32)
            rnd = random.Random(seed)
            vec = [rnd.uniform(-1, 1) for _ in range(self.dim)]
            norm = np.linalg.norm(vec)
            if norm == 0:
                norm = 1.0
            vec = (np.array(vec) / norm).tolist()
            vectors.append(vec)
        return vectors


def get_embedder() -> EmbeddingProvider:
    provider = os.environ.get("EMBEDDING_PROVIDER", "local").lower()
    # Placeholder for future OpenAI or HF providers
    return LocalHashEmbedder()
