"""답변 품질 개선 회귀 테스트: Markdown 하위 절 합치기, 라우팅 어휘."""

import pytest

from app.generation.chat import SECTION_CHARS, merge_sections, section_key
from app.retrieval.router import fix_terms, route
from app.schemas import Chunk


def md(cid, no, title, text, path=None):
    return Chunk(
        chunk_id=cid, doc_id="M01_x", source_file="synthetic/manuals/M01_x.md", page_start=2, page_end=2,
        section_no=no, section_title=title, text=text,
        section_path=path or f"2장 집전 > 2.1 판토그래프 상승 불능 > {no} {title}",
    )


def pool_of(chunks):
    pool = {}
    for c in chunks:
        pool.setdefault((c.doc_id, section_key(c)), []).append(c)
    return pool


def test_merge_keeps_action_procedure_when_only_symptom_hit():
    head = md("h", "2.1", "판토그래프 상승 불능", "① 집전판", "2장 집전 > 2.1 판토그래프 상승 불능")
    head.figure_refs = ["synthetic/images/M01-03.png"]
    sym = md("a", "2.1.1", "현상", "판토가 올라가지 않는다")
    act = md("b", "2.1.3", "조치 절차", "1) 보조 공기압축기를 투입한다")
    pdf = Chunk(chunk_id="p", doc_id="pdf", source_file="x.pdf", page_start=1, page_end=1, section_no="2.3", text="t")
    out = merge_sections([(sym, 0.9), (pdf, 0.5), (act, 0.4)], pool_of([head, sym, act]))
    assert [c.section_no for c, _ in out] == ["2.1", "2.3"]  # 같은 절은 한 근거로, PDF는 그대로
    m = out[0][0]
    assert m.section_title == "판토그래프 상승 불능" and m.section_path == "2장 집전 > 2.1 판토그래프 상승 불능"
    assert "보조 공기압축기" in m.text and "[2.1.1 현상]" in m.text and m.figure_refs == head.figure_refs


def test_merge_drops_non_action_parts_when_too_long():
    sym = md("a", "2.1.1", "현상", "가" * SECTION_CHARS)
    act = md("b", "2.1.3", "조치 절차", "1) 조치")
    msg = md("c", "2.1.4", "안내방송 예시", "나" * 500)
    m = merge_sections([(act, 1.0)], pool_of([sym, act, msg]))[0][0]
    assert "1) 조치" in m.text and len(m.text) <= SECTION_CHARS + 50


@pytest.mark.parametrize("q,kind", [
    ("무슨 기능 있어?", "meta"),
    ("뭐 물어볼 수 있어?", "meta"),
    ("코레일챗 소개해줘", "meta"),
    ("도와줘", "clarify"),
    ("엘베 멈췄어", "manual"),
    ("KH-300 판토그래프 상승 불능", "manual"),  # 차량 형식은 고장코드가 아니다
    ("M01 2.1 보여줘", "manual"),
    ("PT101 떴어", "error_code"),
])
def test_route_edge_cases(q, kind):
    assert route(fix_terms(q)).kind == kind


def test_term_fixes():
    assert fix_terms("엘베 갇힘") == "엘리베이터 갇힘"
    assert fix_terms("팬토 안 올라가") == "판토 안 올라가"
    assert "승강장 안전문" in fix_terms("스크린 도어 안 닫혀")
    assert fix_terms(fix_terms("스크린도어")) == fix_terms("스크린도어")


# --- 고장코드 답·보고서 사실 확인 ---

from app.generation.chat import ChatService, error_code_answer  # noqa: E402
from app.generation.prompts import NOT_FOUND  # noqa: E402


class Retr:
    has_error_codes = True

    def __init__(self, chunks):
        self.chunks = chunks

    def find_error_code(self, code):
        return None

    def retrieve(self, query, rt, top_k=None, mode="hybrid"):
        return [(c, 0.1) for c in self.chunks]


class LLM:
    def __init__(self, answer):
        self.answer, self.calls = answer, 0

    def chat(self, messages, format=None):
        self.calls += 1
        return self.answer

    def stream(self, messages):
        raise AssertionError("보고서는 토큰을 흘리지 않는다")


def test_error_code_answer_splits_steps_and_cites_section():
    row = Chunk(chunk_id="r", doc_id="error_codes", source_file="t.csv", doc_type="error_code", page_start=0,
                page_end=0, error_code="PT101", equipment="판토그래프",
                text="에러코드: PT101\n조치: 1) MR 확인 2) 예비 판토 전환\n관련 매뉴얼: M01 2.1")
    sec = md("s", "2.1", "판토그래프 상승 불능", "본문")
    a = error_code_answer(row, sec)
    assert "1. MR 확인 [1]" in a and "2. 예비 판토 전환 [1]" in a
    assert "상세 절차: 매뉴얼 M01 2.1 판토그래프 상승 불능 [2]" in a and "관련 매뉴얼" not in a


def test_unknown_code_only_gets_fixed_refusal():
    svc = ChatService(Retr([md("a", "2.1.3", "조치 절차", "x")]), LLM("1. x [1]"))
    _, rt, hits, a = svc.answer("PT999 떴어")
    assert a.startswith(NOT_FOUND) and "PT999" in a and hits == [] and svc.llm.calls == 0


def test_report_is_grounded_and_streamed_once():
    pdf = Chunk(chunk_id="p", doc_id="d", source_file="d.pdf", page_start=1, page_end=1, section_no="2.3",
                section_title="화재", text="본문")
    draft = "# 열차 화재 보고\n## 1. 발생 개요\n- 장소: 서울역\n- 내용: 열차 화재\n## 2. 조치 현황\n- 소화기로 진화함"
    svc = ChatService(Retr([pdf]), LLM(draft))
    svc.sessions.append("s", "오송역 열차 화재야", "1. 대피 [1]")
    _, rt, _, it = svc.stream("보고서 작성해줘", "s", None, None)
    (text,) = list(it)
    assert rt.statement.startswith("오송역 열차 화재야")
    assert "서울역" not in text and "소화기" not in text and "- 내용: 열차 화재" in text
    assert "매뉴얼상 조치 기준" in text and svc.sessions.get("s")[-1]["content"] == text


def test_long_section_keeps_step_pieces_over_description():
    # 새 청커는 긴 ## 절을 ~1000자 조각으로 나눈다. 조각을 합칠 때 "1) …" 단계가 든 조각을 남긴다
    a = md("p0", "2.1", "갇힘 구출", "현상 설명 " * 150, "2장 > 2.1 갇힘 구출")
    b = md("p1", "2.1", "갇힘 구출", "안내 문구 " * 150, "2장 > 2.1 갇힘 구출")
    c = md("p2", "2.1", "갇힘 구출", "1) 주전원 차단\n2) 브레이크 개방 " + "가" * 900, "2장 > 2.1 갇힘 구출")
    m = merge_sections([(a, 1.0)], pool_of([a, b, c]))[0][0]
    assert "1) 주전원 차단" in m.text and "현상 설명" in m.text and "안내 문구" not in m.text


def test_vehicle_answers_get_no_catenary_warning():
    from app.services.safety import safety_warnings

    assert safety_warnings("VCB 트립. 가선전압 정상이면 재투입, 원인이 접지(지락)이면 투입 금지") == []
    assert safety_warnings("SIV 고장 시 연장급전 확인, 배전반 차단기 재투입") == []
    assert safety_warnings("급전 차단기 트립")  # 전철전력 쪽은 그대로 경고
