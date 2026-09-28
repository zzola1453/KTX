"""서비스 객체 조립. API·CLI·평가 스크립트가 같은 구성을 쓰도록 한 곳에서 만든다."""

import threading

from app.config import get_settings
from app.generation.chat import ChatService
from app.generation.llm import LLM
from app.generation.selector import EvidenceSelector
from app.retrieval.bm25 import BM25Index
from app.retrieval.embedder import Embedder
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.synonyms import Synonyms
from app.retrieval.vector_store import VectorStore

_lock = threading.Lock()
_service: ChatService | None = None


def build_retriever(rerank: bool | None = None) -> HybridRetriever:
    s = get_settings()
    bm25 = BM25Index.load(s.bm25_path) if s.bm25_path.exists() else None
    if bm25 is not None:
        bm25.synonyms = Synonyms.load(s.synonyms_path)
    reranker = None
    if s.rerank_on if rerank is None else rerank:
        from app.retrieval.reranker import Reranker

        reranker = Reranker(s.rerank_model)
    return HybridRetriever(Embedder(), VectorStore(), bm25, reranker)


def build_service(model: str | None = None, select: bool | None = None) -> ChatService:
    s = get_settings()
    llm = LLM(model=model)
    selector = EvidenceSelector(llm) if (s.select_on if select is None else select) else None
    return ChatService(build_retriever(), llm, selector=selector)


def get_service() -> ChatService:
    global _service
    with _lock:
        if _service is None:
            _service = build_service()
        return _service


def reset_service() -> None:
    """재색인 후 BM25 인덱스를 다시 읽도록 초기화 (세션 이력도 초기화됨)."""
    global _service
    with _lock:
        _service = None
