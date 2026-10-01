import re
import threading
import uuid
from collections import OrderedDict, deque
from collections.abc import Iterator

from app.generation.llm import LLM
from app.generation.prompts import CLARIFY_ANSWER, NOT_FOUND, SYSTEM_PROMPT, build_user_prompt, meta_answer
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.router import DOMAIN_RE, route
from app.schemas import Chunk, Source

MAX_TURNS = 4  # 세션당 최근 대화 턴 수 (질문·답변 한 쌍 = 1턴)
MAX_SESSIONS = 1000  # 오래 켜 두는 사내 서버에서 세션이 끝없이 쌓이지 않게 가장 오래 안 쓴 것부터 버린다
# 앞 질문을 이어받는 표현. 이게 있거나 설비·상황 어휘가 없으면("그럼 서울교통공사는?") 후속 질문으로 본다.
FOLLOWUP_RE = re.compile(r"^\s*(?:그럼|그러면|그리고|그\s*다음|다음은|또|만약|이때|그때|그런데|근데|그\s*경우)")


class SessionStore:
    """MVP용 인메모리 대화 이력. 서버 재시작 시 사라진다."""

    def __init__(self):
        self._data: OrderedDict[str, deque] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, sid: str) -> list[dict]:
        with self._lock:
            return list(self._data.get(sid, []))

    def append(self, sid: str, question: str, answer: str) -> None:
        with self._lock:
            q = self._data.setdefault(sid, deque(maxlen=MAX_TURNS * 2))
            self._data.move_to_end(sid)
            while len(self._data) > MAX_SESSIONS:
                self._data.popitem(last=False)
            q.append({"role": "user", "content": question})
            q.append({"role": "assistant", "content": answer})


def is_found(answer: str) -> bool:
    return not answer.strip().startswith(NOT_FOUND)


# [1] 외에 작은 모델이 쓰는 [1-2](범위), [1, 2](나열)도 인용으로 본다. app.js의 인용 칩 정규식과 맞춰 둘 것.
CITE_RE = re.compile(r"\[(\d{1,2}(?:\s*[-~,]\s*\d{1,2})*)\]")


def cite_numbers(answer: str) -> set[int]:
    nums: set[int] = set()
    for group in CITE_RE.findall(answer):
        for part in group.split(","):
            a, _, b = re.sub(r"\s", "", part).replace("~", "-").partition("-")
            lo, hi = int(a), int(b or a)
            nums.update(range(lo, hi + 1) if lo <= hi else (lo,))
    return nums


def cited_hits(answer: str, hits: list[tuple[Chunk, float]]) -> list[tuple[Chunk, float]]:
    """답변에 [n]으로 인용된 근거만 남긴다. 인용 표기가 없으면 검색 결과 전체를 돌려준다."""
    if not is_found(answer):
        return []
    nums = cite_numbers(answer)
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
        # 후속 질문("그 다음엔?")도 검색되도록 직전 사용자 질문을 붙인다.
        # 주제를 바꾼 새 질문에 붙이면 직전 주제의 섹션이 검색 결과에 섞이므로 후속 질문일 때만 붙인다.
        # ponytail: 표현 기반 휴리스틱. 다중 턴 평가셋이 생기면 LLM 질의 재작성과 비교할 것
        prev = [m["content"] for m in history if m["role"] == "user"]
        clarified = bool(history) and history[-1]["content"] == CLARIFY_ANSWER  # 되물음에 대한 답("승강장 안전문")
        if prev and (clarified or FOLLOWUP_RE.search(question) or not DOMAIN_RE.search(question)):
            return f"{prev[-1]} {question}"
        return question

    def prepare(self, question: str, session_id: str | None, top_k: int | None, org: str | None):
        sid = session_id or uuid.uuid4().hex
        history = self.sessions.get(sid)
        rt = route(question, org)
        if rt.kind == "meta":
            # 챗봇 자신에 대한 질문은 검색·생성을 건너뛴다. 세션 이력에도 남기지 않는다.
            # (_search_query가 직전 질문을 검색어에 붙이므로 다음 질문의 검색어가 오염된다)
            return sid, rt, [], []
        if rt.kind == "clarify":
            return sid, rt, [], []
        sq = self._search_query(question, history)
        hits = self.retriever.retrieve(sq, rt, top_k)
        if self.selector is not None:
            hits = self.selector.select(question, hits)
        # 작은 모델(7b)은 대화 이력을 보고도 "그럼 서울교통공사는?"이 무엇을 묻는지 잇지 못해 NOT_FOUND로 답한다.
        # 후속 질문이면 앞 질문을 질문 칸에 함께 적어 준다.
        asked = question if sq == question else f"{question} (앞 질문: {sq[: -len(question) - 1]})"
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            *history,
            {"role": "user", "content": build_user_prompt(asked, [c for c, _ in hits])},
        ]
        return sid, rt, hits, messages

    def answer(self, question: str, session_id: str | None = None, top_k: int | None = None, org: str | None = None):
        sid, rt, hits, messages = self.prepare(question, session_id, top_k, org)
        if rt.kind == "meta":
            return sid, rt, [], meta_answer(question)
        if rt.kind == "clarify":
            self.sessions.append(sid, question, CLARIFY_ANSWER)
            return sid, rt, [], CLARIFY_ANSWER
        text = self.llm.chat(messages)
        self.sessions.append(sid, question, text)
        return sid, rt, hits, text

    def stream(
        self, question: str, session_id: str | None = None, top_k: int | None = None, org: str | None = None
    ) -> tuple[str, object, list, Iterator[str]]:
        sid, rt, hits, messages = self.prepare(question, session_id, top_k, org)
        if rt.kind == "meta":
            return sid, rt, [], iter([meta_answer(question)])
        if rt.kind == "clarify":
            self.sessions.append(sid, question, CLARIFY_ANSWER)
            return sid, rt, [], iter([CLARIFY_ANSWER])

        def gen() -> Iterator[str]:
            buf = []
            for tok in self.llm.stream(messages):
                buf.append(tok)
                yield tok
            self.sessions.append(sid, question, "".join(buf))

        return sid, rt, hits, gen()
