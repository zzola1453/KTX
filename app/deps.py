"""서비스 객체 조립. API·CLI·평가 스크립트가 같은 구성을 쓰도록 한 곳에서 만든다."""

import logging
import threading

from app.config import get_settings
from app.generation.chat import ChatService
from app.generation.llm import LLM
from app.generation.rewriter import QueryRewriter
from app.generation.selector import EvidenceSelector
from app.graph.expander import GraphExpander
from app.graph.store import ConceptGraph
from app.ingest.pipeline import read_jsonl
from app.retrieval.bm25 import BM25Index
from app.retrieval.embedder import Embedder
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.synonyms import Synonyms
from app.retrieval.vector_store import VectorStore

log = logging.getLogger(__name__)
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


def section_titles(chunks_path) -> list[str]:
    """재작성 프롬프트에 넣을 매뉴얼 용어 (섹션 제목, 등장 순서대로 중복 제거)"""
    if not chunks_path.exists():
        return []
    return list(dict.fromkeys(c.section_title for c in read_jsonl(chunks_path) if c.section_title))


def build_service(
    model: str | None = None,
    select: bool | None = None,
    graph: bool | None = None,
    rewrite: bool | None = None,
    vocab: bool | None = None,
) -> ChatService:
    s = get_settings()
    llm = LLM(model=model)
    selector = EvidenceSelector(llm) if (s.select_on if select is None else select) else None
    rewriter = None
    if s.rewrite_on if rewrite is None else rewrite:
        titles = section_titles(s.chunks_path) if (s.rewrite_vocab if vocab is None else vocab) else None
        rewriter = QueryRewriter(llm, titles)
    expander = None
    if s.graph_on if graph is None else graph:
        if s.graph_path.exists():
            expander = GraphExpander(ConceptGraph.load(s.graph_path), read_jsonl(s.chunks_path), llm)
        else:
            log.warning("GRAPH_ON 이지만 %s 가 없어 그래프 확장을 끕니다 (scripts/build_graph.py 실행 필요)", s.graph_path)
    return ChatService(build_retriever(), llm, selector=selector, expander=expander, rewriter=rewriter)


def get_service() -> ChatService:
    global _service
    with _lock:
        if _service is None:
            _service = build_service()
        return _service


_debug_service: ChatService | None = None


def get_debug_service() -> ChatService:
    """디버그 화면(/debug)용. GRAPH_ON과 관계없이 graph.json이 있으면 그래프 확장을 붙여 두고 요청마다 켜고 끈다.
    대화 이력은 채팅 화면과 따로 쌓인다."""
    global _debug_service
    with _lock:
        if _debug_service is None:
            _debug_service = build_service(graph=get_settings().graph_path.exists())
        return _debug_service


def reset_service() -> None:
    """재색인 후 BM25 인덱스를 다시 읽도록 초기화 (세션 이력도 초기화됨)."""
    global _service, _debug_service
    with _lock:
        _service = None
        _debug_service = None
