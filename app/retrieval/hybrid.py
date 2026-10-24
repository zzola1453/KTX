import re

from app.config import get_settings
from app.retrieval.bm25 import BM25Index
from app.retrieval.embedder import Embedder
from app.retrieval.router import Route
from app.retrieval.vector_store import VectorStore
from app.schemas import Chunk

# 일반 검색 대상. 고장 이력·보고서는 search_cases, 용어집은 glossary()로 따로 쓴다
DEFAULT_DOC_TYPES = ["manual", "error_code"]


def norm_code(code: str) -> str:
    return re.sub(r"[\s-]", "", code).upper()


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
        mem = bm25.chunks if bm25 else []
        self._codes = {norm_code(c.error_code): c for c in mem if c.doc_type == "error_code" and c.error_code}
        self._glossary = [c for c in mem if c.doc_type == "glossary"]

    @property
    def has_error_codes(self) -> bool:
        return bool(self._codes)

    def find_error_code(self, code: str) -> Chunk | None:
        """에러코드 표에서 정확 일치 (하이픈·대소문자 무시)."""
        return self._codes.get(norm_code(code))

    def glossary(self) -> list[dict]:
        return [
            {"term": c.meta.get("term"), "abbr": c.meta.get("abbr"), "definition": c.meta.get("definition", ""),
             "manual_ref": c.meta.get("manual_ref")}
            for c in self._glossary
        ]

    def search_cases(self, query: str, k: int = 3) -> list[tuple[Chunk, float]]:
        """과거 고장 이력·작성된 보고서(repair_report) 상위 k."""
        return self._search(query, {"doc_type": "repair_report"}, 1.0, 1.0)[:k]

    def _search(self, query: str, conditions: dict, dense_w: float, sparse_w: float, mode: str = "hybrid"):
        n = self.s.retrieve_top_k
        dense = self.store.search(self.embedder.embed_one(query), n, conditions) if mode != "bm25" else []
        sparse = self.bm25.search(query, n, conditions) if self.bm25 and mode != "dense" else []
        if mode == "dense":
            return dense
        if mode == "bm25":
            return sparse
        return rrf_fuse([dense, sparse], [dense_w, sparse_w], self.s.rrf_k)

    def retrieve(
        self, query: str, rt: Route, top_k: int | None = None, mode: str = "hybrid"
    ) -> list[tuple[Chunk, float]]:
        """mode: dense | bm25 | hybrid (평가 비교용). 조건에 doc_type이 없으면 매뉴얼·에러코드만."""
        top_k = top_k or self.s.final_top_k
        n = self.s.retrieve_top_k
        conds = rt.conditions if "doc_type" in rt.conditions else {**rt.conditions, "doc_type": DEFAULT_DOC_TYPES}
        fused = self._search(query, conds, rt.dense_weight, rt.sparse_weight, mode)

        if self.reranker is not None:
            fused = self.reranker.rerank(query, fused[:n])
        if rt.org_hint:
            fused = prefer_org(fused, rt.org_hint)
        return fused[:top_k]
