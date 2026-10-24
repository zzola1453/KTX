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
