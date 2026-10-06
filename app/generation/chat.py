import re
import threading
import time
import uuid
from collections import OrderedDict, deque
from collections.abc import Iterator

from app.config import get_settings
from app.generation.llm import LLM
from app.generation.prompts import CLARIFY_ANSWER, NOT_FOUND, SYSTEM_PROMPT, build_user_prompt, meta_answer
from app.retrieval.hybrid import HybridRetriever, brief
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


def _clarified(history: list[dict]) -> bool:
    """직전 답이 되묻기였는지. 그렇다면 이번 입력("승강장 안전문")은 원래 질문에 대한 답이다."""
    return bool(history) and history[-1]["content"] == CLARIFY_ANSWER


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


class _Lap:
    """trace["timings"]에 단계별 소요 시간(초)을 적는다."""

    def __init__(self, trace: dict):
        self.timings = trace.setdefault("timings", {})
        self.t = time.perf_counter()

    def __call__(self, name: str) -> None:
        now = time.perf_counter()
        self.timings[name] = round(now - self.t, 3)
        self.t = now


class ChatService:
    def __init__(
        self,
        retriever: HybridRetriever,
        llm: LLM,
        sessions: SessionStore | None = None,
        selector=None,
        expander=None,
        rewriter=None,
    ):
        self.retriever = retriever
        self.llm = llm
        self.sessions = sessions or SessionStore()
        self.selector = selector  # EvidenceSelector | None
        self.expander = expander  # GraphExpander | None
        self.rewriter = rewriter  # QueryRewriter | None

    def _search_query(self, question: str, history: list[dict]) -> str:
        # 후속 질문("그 다음엔?")도 검색되도록 직전 사용자 질문을 붙인다.
        # 주제를 바꾼 새 질문에 붙이면 직전 주제의 섹션이 검색 결과에 섞이므로 후속 질문일 때만 붙인다.
        # 질의 재작성(rewriter)이 없거나 실패했을 때 쓰는 표현 기반 휴리스틱
        prev = [m["content"] for m in history if m["role"] == "user"]
        if prev and (_clarified(history) or FOLLOWUP_RE.search(question) or not DOMAIN_RE.search(question)):
            return f"{prev[-1]} {question}"
        return question

    def search_queries(self, question: str, history: list[dict], trace: dict | None = None) -> tuple[str, list[str]]:
        """(앞 질문을 붙인 질문, 검색할 질의 목록). 평가 스크립트도 이걸로 검색 경로를 재현한다.

        재작성이 성공하면 원래 질문(후속이면 앞 질문 포함)과 재작성 질의를 둘 다 검색해 RRF로 합친다.
        재작성만 쓰면 LLM이 지어낸 말("역에 서 있다"→"터널")에 끌려가고, 이미 매뉴얼 용어로 쓴 질문이 오히려 내려간다.
        """
        rw = self.rewriter.rewrite(question, history) if self.rewriter is not None else None
        if trace is not None:
            trace["rewrite"] = None if rw is None else {"query": rw.query, "keywords": rw.keywords, "followup": rw.followup}
            trace["rewrite_status"] = "off" if self.rewriter is None else ("ok" if rw else "failed")
        if rw is None:
            sq = self._search_query(question, history)
            return sq, [sq]
        prev = [m["content"] for m in history if m["role"] == "user"]
        sq = f"{prev[-1]} {question}" if prev and (rw.followup or _clarified(history)) else question
        return sq, [sq, rw.text]

    @staticmethod
    def query_weights(queries: list[str]) -> list[float]:
        """search_queries 결과용 RRF 가중치: [원래 질문, 재작성 질의]"""
        return [get_settings().rewrite_orig_weight] + [1.0] * (len(queries) - 1)

    def prepare(
        self,
        question: str,
        session_id: str | None,
        top_k: int | None,
        org: str | None,
        trace: dict | None = None,
        use_graph: bool = True,
    ):
        """trace를 주면 단계별 중간 결과와 소요 시간을 적는다 (디버그 화면). use_graph=False면 그래프 확장을 건너뛴다."""
        sid = session_id or uuid.uuid4().hex
        history = self.sessions.get(sid)
        t = trace if trace is not None else {}
        lap = _Lap(t)
        rt = route(question, org)
        t["history_turns"] = len(history) // 2
        if rt.kind == "meta":
            # 챗봇 자신에 대한 질문은 검색·생성을 건너뛴다. 세션 이력에도 남기지 않는다.
            # (_search_query가 직전 질문을 검색어에 붙이므로 다음 질문의 검색어가 오염된다)
            return sid, rt, [], []
        if rt.kind == "clarify":
            return sid, rt, [], []
        sq, queries = self.search_queries(question, history, t if trace is not None else None)
        lap("rewrite")
        # trace를 받지 않는 가짜 검색기(테스트)도 쓰므로 trace가 있을 때만 넘긴다
        rtrace = {"trace": t.setdefault("retrieval", [])} if trace is not None else {}
        if len(queries) == 1:
            hits = self.retriever.retrieve(queries[0], rt, top_k, **rtrace)
        else:
            hits = self.retriever.retrieve_many(queries, rt, top_k, self.query_weights(queries), **rtrace)
        t.update(search_question=sq, queries=queries, weights=self.query_weights(queries), merged=brief(hits))
        lap("retrieve")
        # 작은 모델(7b)은 대화 이력을 보고도 "그럼 서울교통공사는?"이 무엇을 묻는지 잇지 못해 NOT_FOUND로 답한다.
        # 후속 질문이면 앞 질문을 질문 칸에 함께 적어 준다. 근거 선택도 같은 이유로 이 문장을 본다.
        asked = question if sq == question else f"{question} (앞 질문: {sq[: -len(question) - 1]})"
        t["asked"] = asked
        if self.selector is not None:
            before = dict(self.selector.stats)
            hits = self.selector.select(asked, hits)
            fell_back = any(self.selector.stats[k] != before[k] for k in ("parse_fail", "empty"))
            t["select"] = {"status": "fallback" if fell_back else "ok", "picked": brief(hits)}
            lap("select")
        else:
            t["select"] = {"status": "off", "picked": brief(hits)}
        notes = {}
        if self.expander is not None and use_graph:
            gtrace = {"trace": t.setdefault("graph", {})} if trace is not None else {}
            hits, notes = self.expander.expand(question, hits, **gtrace)
            lap("graph")
        else:
            t["graph"] = {"status": "off" if self.expander is None else "skipped"}
        t["notes"] = notes
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            *history,
            {"role": "user", "content": build_user_prompt(asked, [c for c, _ in hits], notes)},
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

    def trace(
        self,
        question: str,
        session_id: str | None = None,
        org: str | None = None,
        use_graph: bool = True,
        generate: bool = True,
    ) -> dict:
        """개발자용 디버그 화면(/debug)이 쓰는 한 번의 질의 기록. 답변 경로는 answer()와 같다.

        generate=False면 근거까지만 만들고 LLM 답변·세션 기록은 생략한다."""
        t: dict = {"question": question}
        start = time.perf_counter()
        sid, rt, hits, messages = self.prepare(question, session_id, None, org, trace=t, use_graph=use_graph)
        t["session_id"] = sid
        t["route"] = {"kind": rt.kind, "org_hint": rt.org_hint, "error_codes": rt.error_codes, "conditions": rt.conditions}
        answer = None
        if rt.kind == "meta":
            answer = meta_answer(question)
        elif rt.kind == "clarify":
            answer = CLARIFY_ANSWER
            self.sessions.append(sid, question, answer)
        elif generate:
            lap = _Lap(t)
            answer = self.llm.chat(messages)
            lap("answer")
            self.sessions.append(sid, question, answer)
        notes = t.get("notes", {})
        t["evidence"] = [{**b, "ref": i, "note": notes.get(b["chunk_id"])} for i, b in enumerate(brief(hits), 1)]
        t["prompt"] = messages[-1]["content"] if messages else ""
        t["answer"] = answer
        t["found"] = None if answer is None else is_found(answer)
        t["cited_refs"] = [] if answer is None else sorted(n for n in cite_numbers(answer) if 1 <= n <= len(hits))
        t["model"] = self.llm.model
        t["timings"]["total"] = round(time.perf_counter() - start, 3)
        return t
