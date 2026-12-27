"""FAQ & price-list knowledge base loader and vector index.

Supports two real cosine-similarity retrieval backends:
1. `openrouter`: OpenRouter embeddings API via LangChain `OpenAIEmbeddings`
   (default when OPENROUTER_API_KEY is configured).
2. `local_tfidf`: Lightweight scikit-learn TF-IDF vector index with cosine
   similarity — deterministic, zero extra API cost, useful for offline tests.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from src.config import Settings, load_settings
from src.llm.client import get_embeddings_model


@dataclass(frozen=True)
class KnowledgeChunk:
    chunk_id: str
    section_title: str
    content: str


@dataclass(frozen=True)
class RetrievalHit:
    chunk: KnowledgeChunk
    score: float
    backend: str


def load_markdown_chunks(faq_path: Path) -> list[KnowledgeChunk]:
    """Split the FAQ markdown document into section-level semantic chunks."""
    text = faq_path.read_text(encoding="utf-8")
    sections = re.split(r"(?m)^##\s+", text)
    chunks: list[KnowledgeChunk] = []

    for idx, section in enumerate(sections[1:], start=1):
        lines = section.strip().splitlines()
        if not lines:
            continue
        title = lines[0].strip()
        body = "\n".join(lines[1:]).strip()
        full_content = f"## {title}\n{body}"
        chunks.append(
            KnowledgeChunk(
                chunk_id=f"faq_{idx:02d}",
                section_title=title,
                content=full_content,
            )
        )
    return chunks


class FAQVectorStore:
    """In-process vector index over `data/faq_and_pricelist.md` using cosine similarity."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or load_settings()
        self.chunks = load_markdown_chunks(self.settings.faq_path)
        if not self.chunks:
            raise ValueError(f"No FAQ sections found in {self.settings.faq_path}")

        self.backend = "local_tfidf"
        self._embedder = None
        self._doc_vectors: Optional[np.ndarray] = None
        self._tfidf: Optional[TfidfVectorizer] = None
        self._tfidf_matrix = None
        self._initialized = False

    def _ensure_index(self) -> None:
        if self._initialized:
            return

        provider = self.settings.embedding_provider
        texts = [c.content for c in self.chunks]

        if provider == "openrouter" and self.settings.has_openrouter_key:
            try:
                embedder = get_embeddings_model(self.settings)
                raw_vectors = embedder.embed_documents(texts)
                matrix = np.asarray(raw_vectors, dtype=np.float32)
                norms = np.linalg.norm(matrix, axis=1, keepdims=True) + 1e-12
                self._doc_vectors = matrix / norms
                self._embedder = embedder
                self.backend = f"openrouter:{self.settings.openrouter_embedding_model}"
                self._initialized = True
                return
            except Exception:
                # Fall back cleanly to real TF-IDF cosine similarity if the
                # configured OpenRouter model/plan does not expose embeddings.
                pass

        vectorizer = TfidfVectorizer(ngram_range=(1, 2), stop_words="english")
        self._tfidf_matrix = vectorizer.fit_transform(texts)
        self._tfidf = vectorizer
        self.backend = "local_tfidf"
        self._initialized = True

    def search(self, query: str, top_k: Optional[int] = None) -> list[RetrievalHit]:
        """Return the top-k FAQ chunks ordered by descending cosine similarity."""
        self._ensure_index()
        k = min(top_k or self.settings.rag_top_k, len(self.chunks))

        if self._doc_vectors is not None and self._embedder is not None:
            q_vec = np.asarray(self._embedder.embed_query(query), dtype=np.float32)
            q_vec = q_vec / (np.linalg.norm(q_vec) + 1e-12)
            scores = self._doc_vectors @ q_vec
        else:
            assert self._tfidf is not None and self._tfidf_matrix is not None
            q_mat = self._tfidf.transform([query])
            scores = cosine_similarity(q_mat, self._tfidf_matrix)[0]

        ranked_indices = np.argsort(scores)[::-1][:k]
        return [
            RetrievalHit(
                chunk=self.chunks[int(i)],
                score=round(float(scores[int(i)]), 4),
                backend=self.backend,
            )
            for i in ranked_indices
        ]
