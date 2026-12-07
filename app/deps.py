"""서비스 객체 조립. API·CLI·평가 스크립트가 같은 구성을 쓰도록 한 곳에서 만든다."""

import threading

from app.config import get_settings
from app.generation.chat import ChatService, SessionStore
from app.generation.llm import LLM, RemoteLLM, is_remote
from app.generation.selector import EvidenceSelector
from app.retrieval.bm25 import BM25Index
from app.retrieval.embedder import Embedder
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.synonyms import Synonyms
from app.retrieval.vector_store import VectorStore

_lock = threading.Lock()
_service: ChatService | None = None
_sessions: SessionStore | None = None  # 재색인(reset_service) 후에도 대화 이력을 유지한다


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


def build_service(
    model: str | None = None, select: bool | None = None, sessions: SessionStore | None = None
) -> ChatService:
    """sessions를 안 주면 메모리 세션 (CLI·평가 스크립트). 서버는 get_service가 sqlite 세션을 넘긴다."""
    s = get_settings()
    llm = RemoteLLM(model) if is_remote(model) else LLM(model=model)  # 외부 모델은 비교 평가 전용
    selector = EvidenceSelector(llm) if (s.select_on if select is None else select) else None
    return ChatService(build_retriever(), llm, sessions=sessions, selector=selector)


def get_service() -> ChatService:
    global _service, _sessions
    with _lock:
        if _service is None:
            _sessions = _sessions or SessionStore(get_settings().using_dir / "sessions.db")
            _service = build_service(sessions=_sessions)
        return _service


def reset_service() -> None:
    """재색인 후 BM25 인덱스를 다시 읽도록 초기화. 세션 이력(sqlite)은 그대로 둔다."""
    global _service
    with _lock:
        _service = None
