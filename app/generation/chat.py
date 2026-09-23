import re
import threading
import uuid
from collections import deque
from collections.abc import Iterator

from app.generation.llm import LLM
from app.generation.prompts import META_ANSWER, NOT_FOUND, SYSTEM_PROMPT, build_user_prompt
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.router import route
from app.schemas import Chunk, Source

MAX_TURNS = 4  # 세션당 최근 대화 턴 수 (질문·답변 한 쌍 = 1턴)


class SessionStore:
    """MVP용 인메모리 대화 이력. 서버 재시작 시 사라진다."""

    def __init__(self):
        self._data: dict[str, deque] = {}
        self._lock = threading.Lock()

    def get(self, sid: str) -> list[dict]:
        with self._lock:
            return list(self._data.get(sid, []))

    def append(self, sid: str, question: str, answer: str) -> None:
        with self._lock:
            q = self._data.setdefault(sid, deque(maxlen=MAX_TURNS * 2))
            q.append({"role": "user", "content": question})
            q.append({"role": "assistant", "content": answer})


def is_found(answer: str) -> bool:
    return not answer.strip().startswith(NOT_FOUND)


def cited_hits(answer: str, hits: list[tuple[Chunk, float]]) -> list[tuple[Chunk, float]]:
    """답변에 [n]으로 인용된 근거만 남긴다. 인용 표기가 없으면 검색 결과 전체를 돌려준다."""
    if not is_found(answer):
        return []
    nums = {int(n) for n in re.findall(r"\[(\d{1,2})\]", answer)}
    picked = [h for i, h in enumerate(hits, 1) if i in nums]
    return picked or hits


def to_sources(cited: list[tuple[Chunk, float]], hits: list[tuple[Chunk, float]]) -> list[Source]:
    """cited를 응답용 Source로 바꾼다. ref는 hits 안의 위치(= 답변의 [n] 번호)."""
    refs = {c.chunk_id: i for i, (c, _) in enumerate(hits, 1)}
    return [
        Source(
            ref=refs[c.chunk_id],
            chunk_id=c.chunk_id,
            source_file=c.source_file,
            section_no=c.section_no,
            section_title=c.section_title,
            section_path=c.section_path,
            page_start=c.page_start,
            page_end=c.page_end,
            page_label=c.page_label,
            org=c.org,
            score=round(s, 4),
            snippet=c.text[:200],
        )
        for c, s in cited
    ]


class ChatService:
    def __init__(
        self, retriever: HybridRetriever, llm: LLM, sessions: SessionStore | None = None, selector=None
    ):
        self.retriever = retriever
        self.llm = llm
        self.sessions = sessions or SessionStore()
        self.selector = selector  # EvidenceSelector | None

    def _search_query(self, question: str, history: list[dict]) -> str:
        # 후속 질문("그 다음엔?")도 검색되도록 직전 사용자 질문을 붙인다
        prev = [m["content"] for m in history if m["role"] == "user"]
        return f"{prev[-1]} {question}" if prev else question

    def prepare(self, question: str, session_id: str | None, top_k: int | None, org: str | None):
        sid = session_id or uuid.uuid4().hex
        history = self.sessions.get(sid)
        rt = route(question, org)
        if rt.kind == "meta":
            # 챗봇 자신에 대한 질문은 검색·생성을 건너뛴다. 세션 이력에도 남기지 않는다.
            # (_search_query가 직전 질문을 검색어에 붙이므로 다음 질문의 검색어가 오염된다)
            return sid, rt, [], []
        hits = self.retriever.retrieve(self._search_query(question, history), rt, top_k)
        if self.selector is not None:
            hits = self.selector.select(question, hits)
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            *history,
            {"role": "user", "content": build_user_prompt(question, [c for c, _ in hits])},
        ]
        return sid, rt, hits, messages

    def answer(self, question: str, session_id: str | None = None, top_k: int | None = None, org: str | None = None):
        sid, rt, hits, messages = self.prepare(question, session_id, top_k, org)
        if rt.kind == "meta":
            return sid, rt, [], META_ANSWER
        text = self.llm.chat(messages)
        self.sessions.append(sid, question, text)
        return sid, rt, hits, text

    def stream(
        self, question: str, session_id: str | None = None, top_k: int | None = None, org: str | None = None
    ) -> tuple[str, object, list, Iterator[str]]:
        sid, rt, hits, messages = self.prepare(question, session_id, top_k, org)
        if rt.kind == "meta":
            return sid, rt, [], iter([META_ANSWER])

        def gen() -> Iterator[str]:
            buf = []
            for tok in self.llm.stream(messages):
                buf.append(tok)
                yield tok
            self.sessions.append(sid, question, "".join(buf))

        return sid, rt, hits, gen()
