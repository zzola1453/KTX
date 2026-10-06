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


def brief(hits: list[tuple[Chunk, float]], n: int | None = None) -> list[dict]:
    """디버그 화면용 요약 (섹션 번호·제목·기관·점수)"""
    return [
        {"chunk_id": c.chunk_id, "section_no": c.section_no, "title": c.section_title, "org": c.org, "score": round(s, 4)}
        for c, s in hits[:n]
    ]


def prefer_org(hits: list[tuple[Chunk, float]], org: str) -> list[tuple[Chunk, float]]:
    """질문이 지목하지 않은 기관의 섹션을 뒤로 민다 (나머지는 원래 순위 유지).

    후속 질문 "그럼 서울교통공사는?"은 직전 질문("코레일 절차는?")이 검색어에 붙어 한국철도공사 섹션만 상위에 오른다.
    근거 선택 단계는 올라온 후보 안에서만 고르므로, 기관 구분은 검색 단계에서 해야 한다.
    지목한 기관 섹션을 맨 앞으로 끌어올리면 주제와 무관한 그 기관 섹션까지 올라와서(검증함) 밀어내기만 한다.
    """
    return sorted(hits, key=lambda h: h[0].org not in (org, "공통"))


class HybridRetriever:
    def __init__(self, embedder: Embedder, store: VectorStore, bm25: BM25Index | None, reranker=None):
        self.embedder = embedder
        self.store = store
        self.bm25 = bm25
        self.reranker = reranker
        self.s = get_settings()

    def retrieve(
        self, query: str, rt: Route, top_k: int | None = None, mode: str = "hybrid", trace: list | None = None
    ) -> list[tuple[Chunk, float]]:
        """mode: dense | bm25 | hybrid (평가 비교용). trace를 주면 검색기별 결과를 덧붙인다 (디버그 화면)"""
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
        if rt.org_hint:
            fused = prefer_org(fused, rt.org_hint)
        if trace is not None:
            trace.append({"query": query, "dense": brief(dense), "bm25": brief(sparse), "fused": brief(fused, top_k)})
        return fused[:top_k]

    def retrieve_many(
        self,
        queries: list[str],
        rt: Route,
        top_k: int | None = None,
        weights: list[float] | None = None,
        trace: list | None = None,
    ) -> list[tuple[Chunk, float]]:
        """여러 질의(원래 질문 + 재작성 질의)의 검색 결과를 RRF로 합친다."""
        top_k = top_k or self.s.final_top_k
        lists = [self.retrieve(q, rt, self.s.retrieve_top_k, trace=trace) for q in queries]
        fused = rrf_fuse(lists, weights or [1.0] * len(lists), self.s.rrf_k)
        if rt.org_hint:
            fused = prefer_org(fused, rt.org_hint)
        return fused[:top_k]
