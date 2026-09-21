from app.config import get_settings
from app.retrieval.bm25 import BM25Index
from app.retrieval.embedder import Embedder
from app.retrieval.router import Route
from app.retrieval.vector_store import VectorStore
from app.schemas import Chunk


def rrf_fuse(
    ranked_lists: list[list[tuple[Chunk, float]]], weights: list[float], k: int = 60
) -> list[tuple[Chunk, float]]:
    """Reciprocal Rank Fusion. 점수 스케일이 다른 dense/BM25 결과를 순위로 결합한다."""
    scores: dict[str, float] = {}
    by_id: dict[str, Chunk] = {}
    for ranked, w in zip(ranked_lists, weights, strict=True):
        for rank, (chunk, _) in enumerate(ranked):
            scores[chunk.chunk_id] = scores.get(chunk.chunk_id, 0.0) + w / (k + rank + 1)
            by_id[chunk.chunk_id] = chunk
    return sorted(((by_id[cid], s) for cid, s in scores.items()), key=lambda x: x[1], reverse=True)


class HybridRetriever:
    def __init__(self, embedder: Embedder, store: VectorStore, bm25: BM25Index | None, reranker=None):
        self.embedder = embedder
        self.store = store
        self.bm25 = bm25
        self.reranker = reranker
        self.s = get_settings()

    def retrieve(
        self, query: str, rt: Route, top_k: int | None = None, mode: str = "hybrid"
    ) -> list[tuple[Chunk, float]]:
        """mode: dense | bm25 | hybrid (평가 비교용)"""
        top_k = top_k or self.s.final_top_k
        n = self.s.retrieve_top_k
        dense = self.store.search(self.embedder.embed_one(query), n, rt.conditions) if mode != "bm25" else []
        sparse = self.bm25.search(query, n, rt.conditions) if self.bm25 and mode != "dense" else []

        if mode == "dense":
            fused = dense
        elif mode == "bm25":
            fused = sparse
        else:
            fused = rrf_fuse([dense, sparse], [rt.dense_weight, rt.sparse_weight], self.s.rrf_k)

        if self.reranker is not None:
            fused = self.reranker.rerank(query, fused[:n])
        return fused[:top_k]
