import logging
import re
import sqlite3
import threading
import uuid
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

from app.config import get_settings
from app.generation.llm import LLM
from app.generation.prompts import (
    CLARIFY_ANSWER,
    NOT_FOUND,
    REPORT_SEARCH_PROMPT,
    RETRY_PROMPT,
    SYSTEM_PROMPT,
    build_user_prompt,
    ground_report,
    form_heading_no,
    manual_section,
    meta_answer,
    now_label,
    report_prompt,
)
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.router import DOMAIN_RE, SPECIFIC_RE, fix_terms, route, strip_report
from app.schemas import Case, Chunk, Source
from app.services import media
from app.services.library import figure_urls, source_url
from app.services.safety import warnings_for

log = logging.getLogger(__name__)

MAX_TURNS = 4  # 세션당 최근 대화 턴 수 (질문·답변 한 쌍 = 1턴)
MAX_SESSIONS = 1000  # 오래 켜 두는 사내 서버에서 세션이 끝없이 쌓이지 않게 가장 오래 안 쓴 것부터 버린다
# 앞 질문을 이어받는 표현. 이게 있거나 설비·상황 어휘가 없으면("그럼 서울교통공사는?") 후속 질문으로 본다.
# 일반 검토보고서(F00)의 주제가 있는지: '요약·검토' 같은 요청어를 빼고 두 글자 이상 남아야 한다
REPORT_TOPIC_RE = re.compile(r"(?!요약|검토|분석|현황|정리|브리핑|비교)[가-힣A-Za-z0-9]{2,}")
FOLLOWUP_RE = re.compile(r"^\s*(?:그럼|그러면|그리고|그\s*다음|다음은|또|만약|이때|그때|그런데|근데|그\s*경우)")


class SessionStore:
    """대화 이력 (sqlite3). 서버를 재시작해도 남는다. path=":memory:"면 프로세스 안에서만 (테스트·CLI)."""

    def __init__(self, path: str | Path = ":memory:"):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()  # ponytail: 연결 하나를 잠가 쓴다. 동시 사용자가 수백 명이면 연결 풀로
        with self._db:
            self._db.executescript(
                "CREATE TABLE IF NOT EXISTS sessions (sid TEXT PRIMARY KEY, touched INTEGER NOT NULL);"
                "CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY AUTOINCREMENT,"
                " sid TEXT NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL);"
                "CREATE INDEX IF NOT EXISTS messages_sid ON messages(sid, id);"
            )

    def get(self, sid: str) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT role, content FROM messages WHERE sid=? ORDER BY id", (sid,)).fetchall()
        return [{"role": r, "content": c} for r, c in rows]

    def append(self, sid: str, question: str, answer: str) -> None:
        with self._lock, self._db:
            db = self._db
            # touched는 시각이 아니라 일련번호 (Windows 시계 해상도로 순서가 뒤섞이지 않게)
            db.execute(
                "INSERT INTO sessions VALUES (?, (SELECT COALESCE(MAX(touched), 0) + 1 FROM sessions))"
                " ON CONFLICT(sid) DO UPDATE SET touched=excluded.touched",
                (sid,),
            )
            db.executemany(
                "INSERT INTO messages (sid, role, content) VALUES (?, ?, ?)",
                [(sid, "user", question), (sid, "assistant", answer)],
            )
            db.execute(
                "DELETE FROM messages WHERE sid=? AND id NOT IN"
                " (SELECT id FROM messages WHERE sid=? ORDER BY id DESC LIMIT ?)",
                (sid, sid, MAX_TURNS * 2),
            )
            # 가장 오래 안 쓴 세션부터 버린다
            old = "SELECT sid FROM sessions ORDER BY touched DESC LIMIT -1 OFFSET ?"
            db.execute(f"DELETE FROM messages WHERE sid IN ({old})", (MAX_SESSIONS,))
            db.execute(f"DELETE FROM sessions WHERE sid IN ({old})", (MAX_SESSIONS,))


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


SECTION_NO_RE = re.compile(r"\d+(?:\.\d+)+")


def fix_cites(text: str, hits: list[tuple[Chunk, float]]) -> str:
    """작은 모델이 [n] 대신 쓰는 [6.3.3], [M01 2.1], [근거 1]을 [n]으로 바꾼다. 못 맞추면 그대로 둔다 (체크박스 [ ]도 그대로)."""
    def sub(m: re.Match) -> str:
        inner = m.group(1).strip()
        if CITE_RE.fullmatch(m.group(0)):
            return m.group(0)
        if n := re.fullmatch(r"근거\s*(\d{1,2})", inner):
            return f"[{n.group(1)}]"
        if not (num := SECTION_NO_RE.search(inner)):
            return m.group(0)
        doc = re.search(r"[A-Z]\d{2}", inner)
        best, best_len = 0, 0  # 인용한 절과 같거나 그 상위 절인 근거 중 가장 구체적인 것
        for i, (c, _) in enumerate(hits, 1):
            s = c.section_no or ""
            if s and (num.group() == s or num.group().startswith(s + ".")) and len(s) > best_len:
                if not doc or c.doc_id.startswith(doc.group()):
                    best, best_len = i, len(s)
        return f"[{best}]" if best else m.group(0)

    return re.sub(r"\[([^\[\]\n]{1,30})\]", sub, text)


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
            doc_type=c.doc_type,
            url=source_url(c),
            figures=figure_urls(c),
            updated=getattr(c, "updated", None),
        )
        for c, s in cited
    ]


def to_case(c: Chunk) -> Case:
    """고장 이력 행·작성된 보고서 청크 → '과거 유사 사례' 카드"""
    m = getattr(c, "meta", None) or {}
    try:
        downtime = int(m["downtime_min"]) if m.get("downtime_min") not in (None, "") else None
    except (TypeError, ValueError):
        downtime = None
    return Case(
        id=str(m.get("id") or c.chunk_id),
        date=m.get("date"),
        location=m.get("location"),
        equipment=m.get("equipment") or c.equipment,
        error_code=m.get("error_code") or c.error_code,
        summary=m.get("title") or c.text[:200],  # 작성된 보고서는 본문 앞이 결재란이라 제목을 쓴다
        result=m.get("result"),
        downtime_min=downtime,
        manual_ref=m.get("manual_ref"),
        url=source_url(c),
    )


def case_related(case: Case, question: str, hits) -> bool:
    """검색 상위 사례라도 답변 근거와 무관하면 버린다 (규정 질문에 고장 사례가 붙는 문제).
    같은 고장코드를 물었거나, 사례의 manual_ref가 근거 섹션(하위 섹션 포함)과 같으면 관련 사례로 본다.
    ponytail: manual_ref 없는 작성 보고서는 고장코드가 맞을 때만 나온다. 보고서에 근거 섹션을 기록하면 넓힐 것"""
    if case.error_code and case.error_code.replace("-", "").upper() in question.replace("-", "").upper():
        return True
    doc, _, sec = (case.manual_ref or "").partition(" ")
    if not sec:
        return False
    for c, _ in hits:
        m = getattr(c, "meta", None) or {}
        if m.get("manual_ref") == case.manual_ref:  # 에러코드 행 근거
            return True
        no = c.section_no or ""
        if c.doc_id.startswith(doc) and (no == sec or no.startswith(sec + ".")):
            return True
    return False


SECTION_CHARS = 2400  # 합친 섹션 하나의 최대 글자 수 (가상 매뉴얼 98개 절 중 1개만 넘는다)
CONTEXT_CHARS = 6000  # 답변 프롬프트의 근거 전체 글자 수. 이력 4턴과 함께 num_ctx 8192를 넘지 않게
KEEP_TITLE_RE = re.compile(r"조치|절차|취급|기준")  # 글자 수를 넘으면 이 하위 절을 마지막까지 남긴다
STEPS_RE = re.compile(r"^\s*\d{1,2}\)", re.M)  # 조치 단계 "1) …"가 든 청크 (절 안 순서로 나뉜 긴 절에서 남긴다)


def section_key(c: Chunk) -> str | None:
    """Markdown 매뉴얼의 하위 절('2.1.3 조치 절차')·머리 청크('2.1') → 상위 절 번호 '2.1'. 그 외(PDF·표)는 None."""
    parts = (c.section_no or "").split(".")
    if c.doc_type != "manual" or not c.source_file.endswith(".md") or len(parts) < 2:
        return None
    return ".".join(parts[:2])


def merge_section(parts: list[Chunk], must: set[str]) -> Chunk:
    """같은 상위 절의 청크를 하나로 합친다. 너무 길면 검색에 걸린 청크와 '조치·절차' 하위 절을 남기고 나머지를 뺀다."""
    total = sum(len(c.text) for c in parts)
    drop = set()
    def keep(c: Chunk) -> tuple:
        return c.chunk_id in must, bool(KEEP_TITLE_RE.search(c.section_title or "") or STEPS_RE.search(c.text))

    for c in sorted(parts, key=keep):
        if total <= SECTION_CHARS:
            break
        if c.chunk_id not in must:
            drop.add(c.chunk_id)
            total -= len(c.text)
    kept = [c for c in parts if c.chunk_id not in drop]
    head = kept[0]
    key = section_key(head)
    segs = head.section_path.split(" > ")
    i = next((i for i, s in enumerate(segs) if s.startswith(key + " ")), len(segs) - 1)
    text = "\n".join(
        c.text if c.section_no == key else f"[{c.section_no} {c.section_title}]\n{c.text}" for c in kept
    )
    return head.model_copy(update={
        "section_no": key,
        "section_title": segs[i][len(key) + 1:] if segs[i].startswith(key + " ") else head.section_title,
        "section_path": " > ".join(segs[: i + 1]),
        "text": text,
        "figure_refs": list(dict.fromkeys(f for c in parts for f in c.figure_refs)),
        "updated": max((c.updated for c in parts if c.updated), default=None),
    })


def pool_key(pool: dict, manual_ref: str | None) -> tuple | None:
    """'M05 3.1' → pool 키 (doc_id, '3.1')"""
    doc, _, sec = (manual_ref or "").partition(" ")
    return next((k for k in pool if sec and k[1] == sec and k[0].startswith(doc)), None) if doc else None


def merge_sections(
    hits: list[tuple[Chunk, float]], pool: dict, codes_to_sections: bool = False
) -> list[tuple[Chunk, float]]:
    """Markdown 매뉴얼은 한 고장을 '현상/확인 사항/조치 절차/조치 불가 시' 하위 절로 나눠 청크가 잘게 쪼개진다.
    검색이 '현상' 청크만 잡거나 근거 선택이 '현상'만 고르면 답에 조치 절차가 빠지므로, 상위 절(2.1) 단위로 합친다.
    codes_to_sections: 코드를 묻지 않은 질문이면 고장코드 표 행을 그 행의 manual_ref 섹션으로 바꾼다
    (표 행의 한 줄 요약으로 답하면 절차가 빠지고, 같은 고장의 행 여러 개가 근거 자리를 차지한다).
    pool: (doc_id, 상위 절 번호) → 문서 순서의 청크 목록 (ChatService._section_pool)"""
    out, seen = [], {}
    for c, s in hits:
        key = section_key(c)
        k = (c.doc_id, key) if key else None
        must = c.chunk_id
        if codes_to_sections and c.doc_type == "error_code":
            k, must = pool_key(pool, (c.meta or {}).get("manual_ref")), None
        if not pool.get(k):
            out.append((c, s))
            continue
        if k in seen:
            continue
        seen[k] = {must}  # 가장 높게 걸린 하위 절은 글자 수를 넘어도 남긴다
        out.append((k, s))
    return [
        (merge_section(pool[h], seen[h]), s) if isinstance(h, tuple) else (h, s)
        for h, s in out
    ]


def find_section(retriever, manual_ref: str | None) -> Chunk | None:
    """'M01 2.1' → 해당 매뉴얼 섹션의 첫 청크 (BM25 메모리 청크에서 찾는다)."""
    doc, _, sec = (manual_ref or "").strip().partition(" ")
    bm25 = getattr(retriever, "bm25", None)
    if not doc or not sec or bm25 is None:
        return None
    return next(
        (c for c in bm25.chunks
         if c.section_no == sec.strip() and c.doc_type == "manual"
         and (c.doc_id.startswith(doc) or Path(c.source_file).name.startswith(doc))),
        None,
    )


STEP_RE = re.compile(r"(?:^|\s)(\d{1,2})\)\s*")  # 표 칸 안의 "1) … 2) …"


def error_code_answer(row: Chunk, section: Chunk | None) -> str:
    """에러코드 표 행으로 정해진 답을 만든다 (LLM 없음). [1]=표 행, [2]=manual_ref 섹션."""
    m = getattr(row, "meta", None) or {}
    what = " · ".join(x for x in (row.equipment, m.get("maker")) if x)
    lines = [f"**{row.error_code}**{f' ({what})' if what else ''} 고장코드 표 내용입니다 [1]", ""]
    skip = {"설비", "제조사", "에러코드", "고장코드", "코드"} | ({"관련 매뉴얼"} if section is not None else set())
    action: list[str] = []
    for line in row.text.splitlines():
        key, _, val = (x.strip() for x in line.partition(":"))
        if not key or key in skip:
            continue
        steps = [x.strip() for x in STEP_RE.split(val)[2::2] if x.strip()]
        if len(steps) > 1:  # 조치 칸 "1) … 2) …" → 번호 목록 (화면에서 단계 체크박스가 된다)
            action = [f"**{key}**"] + [f"{i}. {x} [1]" for i, x in enumerate(steps, 1)]
        else:
            lines.append(f"- {line.strip()} [1]")
    if m.get("severity") and "등급:" not in row.text:
        lines.append(f"- 등급: {m['severity']} [1]")
    # 번호 목록을 글머리 목록 중간에 두면 화면에서 목록이 둘로 갈라진다. 체크박스는 맨 위 번호 목록에만 붙어 들여쓰지 않고 뒤로 뺀다
    if action:
        lines += [""] + action
    if section is not None:
        title = " ".join(x for x in (section.section_no, section.section_title) if x)
        lines += ["", f"상세 절차: 매뉴얼 {section.doc_id[:3]} {title} [2]"]
    lines += ["", "※ 현장 규정과 관제 지시를 우선하십시오."]
    return "\n".join(lines)


def unknown_code_answer(codes: list[str]) -> str:
    """표에 없는 코드만 물었을 때. NOT_FOUND로 시작해야 found=false(찾을 수 없음 상자)가 된다."""
    return f"{NOT_FOUND} {', '.join(codes)}는 고장코드 표에 없습니다. 코드나 증상(예: 판토그래프 상승 불능)을 다시 확인해 주세요."


class ChatService:
    def __init__(
        self, retriever: HybridRetriever, llm: LLM, sessions: SessionStore | None = None, selector=None
    ):
        self.retriever = retriever
        self.llm = llm
        self.sessions = sessions or SessionStore()
        self.selector = selector  # EvidenceSelector | None
        self._pool: dict | None = None

    def _section_pool(self) -> dict:
        """(doc_id, 상위 절 번호) → 문서 순서의 청크 목록. BM25 메모리 청크에서 한 번 만든다(재색인 시 서비스가 새로 생김)."""
        if self._pool is None:
            self._pool = {}
            for c in getattr(getattr(self.retriever, "bm25", None), "chunks", None) or []:
                if key := section_key(c):
                    self._pool.setdefault((c.doc_id, key), []).append(c)
        return self._pool

    def with_photo(self, question: str, image: str | None) -> tuple[str, list[str]]:
        """사진이 있으면 VLM 설명을 질문 앞에 붙인다 → (질문, 경고). 모델이 없으면 경고만 붙이고 원래 질문으로."""
        if not image:
            return question, []
        try:
            return f"[사진: {media.describe_image(self.llm.client, image)}] {question}", []
        except Exception as e:  # noqa: BLE001 — 비전 모델이 없거나 사진이 깨져도 답은 한다
            log.warning("사진 분석 실패: %s", e)
            return question, [media.PHOTO_FAIL]

    def extras(self, question: str, rt, answer: str, hits=()) -> tuple[list[str], list[Case]]:
        """응답에 붙는 경고(A6)와 과거 유사 사례(B1). 메타·되묻기에는 붙이지 않는다."""
        if rt.kind in ("meta", "clarify"):
            return [], []
        warnings = warnings_for(question, answer, is_found(answer), rt.weak)
        search_cases = getattr(self.retriever, "search_cases", None)
        cases = []
        if search_cases is not None and rt.kind != "report":
            try:
                cases = [to_case(c) for c, _ in search_cases(question, k=10)]
                cases = [x for x in cases if case_related(x, question, hits)][:3]
            except Exception as e:  # noqa: BLE001 — 사례는 덤이다. 실패해도 답은 나간다
                log.warning("유사 사례 검색 실패: %s", e)
        return warnings, cases

    def _error_code_fast(self, rt) -> list[tuple[Chunk, float]]:
        """에러코드가 표에 있으면 [표 행, manual_ref 섹션]. 없으면 []."""
        find = getattr(self.retriever, "find_error_code", None)
        for code in rt.error_codes if find else ():
            row = find(code)
            if row is not None:
                sec = find_section(self.retriever, (getattr(row, "meta", None) or {}).get("manual_ref"))
                return [(row, 1.0)] + ([(sec, 1.0)] if sec is not None else [])
        return []

    def _search_query(self, question: str, history: list[dict]) -> str:
        # 후속 질문("그 다음엔?")도 검색되도록 직전 사용자 질문을 붙인다.
        # 주제를 바꾼 새 질문에 붙이면 직전 주제의 섹션이 검색 결과에 섞이므로 후속 질문일 때만 붙인다.
        # ponytail: 표현 기반 휴리스틱. 다중 턴 평가셋이 생기면 LLM 질의 재작성과 비교할 것
        prev = [m["content"] for m in history if m["role"] == "user"]
        clarified = bool(history) and history[-1]["content"] == CLARIFY_ANSWER  # 되물음에 대한 답("승강장 안전문")
        if prev and (clarified or FOLLOWUP_RE.search(question) or not DOMAIN_RE.search(question)):
            return f"{prev[-1]} {question}"
        return question

    def _report_keywords(self, text: str) -> str:
        """보고서 진술은 구어("선로로 뛰어들어 사망했어")라 매뉴얼 용어("사상 사고")와 어휘가 달라 검색이 빗나간다.
        검색어만 LLM으로 매뉴얼 용어로 바꾼다. 보고서는 한 번 만드는 문서라 LLM 호출 한 번이 더 들어도 된다."""
        lines = self.llm.chat([
            {"role": "system", "content": REPORT_SEARCH_PROMPT},
            {"role": "user", "content": text},
        ]).strip().splitlines()
        return lines[0].strip()[:80] if lines and lines[0].strip() else text

    def prepare(
        self, question: str, session_id: str | None, top_k: int | None, org: str | None, form: str | None = None
    ):
        sid = session_id or uuid.uuid4().hex
        history = self.sessions.get(sid)
        question = fix_terms(question)  # 음성 인식·오타 교정 ("화제가 났어요" → "화재가 났어요")
        has_codes = bool(getattr(self.retriever, "has_error_codes", False))
        find = getattr(self.retriever, "find_error_code", None)
        is_code = (lambda c: find(c) is not None) if has_codes and find else None
        rt = route(question, org, has_error_code_docs=has_codes, is_code=is_code)
        if rt.kind == "report" and form:
            rt.form = form
        if rt.kind == "error_code":
            if hits := self._error_code_fast(rt):
                rt.answer = error_code_answer(hits[0][0], hits[1][0] if len(hits) > 1 else None)
                return sid, rt, hits, []
            if has_codes and not SPECIFIC_RE.search(question):
                # 표에 없는 코드만 물었다("PT999 떴어"). 매뉴얼을 뒤지면 비슷한 코드의 엉뚱한 절차를 답한다
                rt.answer = unknown_code_answer(rt.error_codes)
                return sid, rt, [], []
            # 설비·증상도 함께 말했으면("PT999 떴는데 판토가 안 올라가") 표 행만 뒤지지 말고 매뉴얼 전체에서 찾는다
            rt.conditions = {k: v for k, v in rt.conditions.items() if k != "doc_type"}
        if rt.kind == "meta":
            # 챗봇 자신에 대한 질문은 검색·생성을 건너뛴다. 세션 이력에도 남기지 않는다.
            # (_search_query가 직전 질문을 검색어에 붙이므로 다음 질문의 검색어가 오염된다)
            return sid, rt, [], []
        # 보고서 요청은 '보고서 작성해줘'를 뺀 주제로 검색한다. 주제가 없으면 직전 질문이 주제가 된다(_search_query).
        topic = strip_report(question) if rt.kind == "report" else question
        if rt.kind == "report" and not history and not (DOMAIN_RE.search(topic) if rt.form != "F00" else REPORT_TOPIC_RE.search(topic)):
            rt = replace(rt, kind="clarify")  # 무엇에 대한 보고서인지 알 수 없음
        if rt.kind == "clarify":
            return sid, rt, [], []
        sq = self._search_query(topic, history)
        # 사고 진술은 매뉴얼 용어로 바꿔 찾는다. 검토보고서(F00)는 문서 주제를 그대로 찾는다
        search = self._report_keywords(sq) if rt.kind == "report" and rt.form != "F00" else sq
        k = top_k or get_settings().final_top_k
        # 하위 절을 합치면 여러 청크가 한 근거로 줄어드므로 넉넉히 받아 합친 뒤 k개로 자른다
        hits = merge_sections(
            self.retriever.retrieve(search, rt, k * 2), self._section_pool(), codes_to_sections=rt.kind != "error_code"
        )[:k]
        if rt.kind == "report" and any(c.doc_type == "manual" for c, _ in hits):
            # 보고서의 '매뉴얼상 조치 기준'은 매뉴얼 원문이어야 한다. 근거 선택이 고장코드 표 행만 고르는 일이 있어 미리 뺀다
            hits = [h for h in hits if h[0].doc_type == "manual"]
        if self.selector is not None:
            # 보고서 요청은 검색어로 고른다. 기관 힌트(기본 한국철도공사)를 붙여 다른 기관 절차를 고르지 않게 한다
            sel_q = (f"{search} ({rt.org_hint})" if rt.org_hint else search) if rt.kind == "report" else question
            picked = self.selector.select(sel_q, hits)
            rt.weak = picked is hits and len(hits) > 1  # 선택 실패·빈 선택(fail-open)이면 원래 hits 그대로 돌아온다
            hits = picked
        # 합친 섹션이 길어 근거가 num_ctx를 넘으면 Ollama가 앞(시스템 프롬프트)부터 잘라 규칙이 사라진다. 뒤 근거부터 뺀다
        total, kept = 0, []
        for h in hits:
            total += len(h[0].text)
            if kept and total > CONTEXT_CHARS:
                break
            kept.append(h)
        hits = kept
        # 작은 모델(7b)은 대화 이력을 보고도 "그럼 서울교통공사는?"이 무엇을 묻는지 잇지 못해 NOT_FOUND로 답한다.
        # 후속 질문이면 앞 질문을 질문 칸에 함께 적어 준다.
        asked = question if sq == topic else f"{question} (앞 질문: {sq[: -len(topic) - 1]})"
        if rt.kind == "report":
            asked += f"\n(작성 시점: {now_label()})"
            # 사실 확인(ground_report) 기준이 되는 사용자 진술. 주제를 앞 질문에서 가져왔으면 앞 질문도 진술이다
            rt.statement = question if sq == topic else f"{sq[: -len(topic) - 1]} {question}"
        messages = [
            {"role": "system", "content": report_prompt(rt.form) if rt.kind == "report" else SYSTEM_PROMPT},
            *history,
            {"role": "user", "content": build_user_prompt(asked, [c for c, _ in hits])},
        ]
        return sid, rt, hits, messages

    def answer(
        self, question: str, session_id: str | None = None, top_k: int | None = None, org: str | None = None,
        form: str | None = None,
    ):
        sid, rt, hits, messages = self.prepare(question, session_id, top_k, org, form)
        if rt.answer is not None:
            self.sessions.append(sid, question, rt.answer)
            return sid, rt, hits, rt.answer
        if rt.kind == "meta":
            return sid, rt, [], meta_answer(question)
        if rt.kind == "clarify":
            self.sessions.append(sid, question, CLARIFY_ANSWER)
            return sid, rt, [], CLARIFY_ANSWER
        text = self.llm.chat(messages)
        if self._doubtful(rt, text, hits):
            text = self._retry(messages, text)
        text = self._finish(rt, fix_cites(text, hits), hits)
        self.sessions.append(sid, question, text)
        return sid, rt, hits, text

    def _doubtful(self, rt, text: str, hits) -> bool:
        """근거 선택이 근거를 골랐는데(weak 아님) 모델이 NOT_FOUND로 답했다. 7b는 같은 근거로도 물을 때마다
        정상 답과 NOT_FOUND를 오간다("레일이 부러졌어요"). 한 번 더 확인시킨다. 보고서는 별도 규칙이라 제외."""
        return (
            rt.kind != "report" and bool(hits) and not is_found(text)
            and self.selector is not None and not getattr(rt, "weak", True)
        )

    def _retry(self, messages: list[dict], text: str) -> str:
        log.info("NOT_FOUND 재확인")
        return self.llm.chat([*messages, {"role": "assistant", "content": text}, {"role": "user", "content": RETRY_PROMPT}])

    def _finish(self, rt, text: str, hits) -> str:
        """보고서면 사용자가 말하지 않은 사실을 걷어내고(ground_report) 매뉴얼 원문을 붙인다. 그 외는 그대로."""
        if rt.kind != "report" or rt.form == "F00":  # 검토보고서는 문서 내용을 옮기므로 사용자 진술 대조·매뉴얼 원문 첨부를 하지 않는다
            return text
        text = ground_report(text, rt.statement or "", rt.form)
        return text + self._manual_tail(rt, text, hits)

    @staticmethod
    def _manual_tail(rt, text: str, hits) -> str:
        """보고서면 모델이 쓴 개요 뒤에 '3. 매뉴얼상 조치 기준'(근거 원문)을 붙인다."""
        if rt.kind != "report" or not is_found(text) or not hits:
            return ""
        return "\n\n" + manual_section([c for c, _ in hits], form_heading_no(rt.form))

    def stream(
        self, question: str, session_id: str | None = None, top_k: int | None = None, org: str | None = None,
        form: str | None = None,
    ) -> tuple[str, object, list, Iterator[str]]:
        sid, rt, hits, messages = self.prepare(question, session_id, top_k, org, form)
        if rt.answer is not None:
            self.sessions.append(sid, question, rt.answer)
            return sid, rt, hits, iter([rt.answer])
        if rt.kind == "meta":
            return sid, rt, [], iter([meta_answer(question)])
        if rt.kind == "clarify":
            self.sessions.append(sid, question, CLARIFY_ANSWER)
            return sid, rt, [], iter([CLARIFY_ANSWER])

        if rt.kind == "report":
            # 보고서는 다 쓴 뒤 사실 확인으로 고쳐지므로 토큰을 흘리지 않고 완성본을 한 번에 보낸다
            def report_gen() -> Iterator[str]:
                text = self._finish(rt, self.llm.chat(messages), hits)
                self.sessions.append(sid, question, text)
                yield text

            return sid, rt, hits, report_gen()

        def gen() -> Iterator[str]:
            toks = iter(self.llm.stream(messages))
            head = ""  # NOT_FOUND인지 알 만큼 모은 뒤 흘린다
            for tok in toks:
                head += tok
                if len(head) >= len(NOT_FOUND):
                    break
            if self._doubtful(rt, head, hits):
                getattr(toks, "close", lambda: None)()
                toks = iter([self._retry(messages, head)])
                head = ""
            buf, pend = [], head
            for tok in toks:
                pend += tok
                if pend.rfind("[") > pend.rfind("]") and len(pend) < 40:
                    continue  # [6.3.3]처럼 잘못 쓴 인용을 고치려면 닫는 ]까지 모아야 한다
                buf.append(fix_cites(pend, hits))
                pend = ""
                yield buf[-1]
            if pend:
                buf.append(fix_cites(pend, hits))
                yield buf[-1]
            self.sessions.append(sid, question, "".join(buf))

        return sid, rt, hits, gen()
