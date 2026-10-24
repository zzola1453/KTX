"""보고서: 사용자 진술에 없는 사실 걷어내기(ground_report), 매뉴얼 원문 싣기, 양식 칸 채우기, 파일 이름."""

import os
import time
from datetime import datetime

from docx import Document

from app.generation import report
from app.generation.prompts import NOT_FOUND, doc_loc, ground_report, manual_section
from app.schemas import Chunk

TODAY = f"{datetime.now():%Y. %m. %d.}"  # 날짜는 작성 시점 근처만 통과한다
# 7b가 실제로 쓴 답변(오송역 선로전환기)을 줄인 것
FABRICATED = f"""# 오송역 21호 선로전환기 전환 불능 장애 보고서
## 1. 발생 개요
- 일시: {TODAY} 10:20경
- 장소: 오송역 21호 선로전환기
- 내용: 선로전환기 전환 불능 장애 발생
- 피해: 없음
## 2. 조치 현황
- 관제사는 관계 열차 기관사에게 장애 발생 사항을 통보함
- 수동 전환 후 운행 재개함
- 작업 인원 6명 투입함
## 3. 작업 절차
1. 선로차단 요청

## 3. 매뉴얼상 조치 기준
### 2.1 전환 불능 (M03) [1]
※ 경고: 텅레일 사이에 손을 넣지 않는다."""


def test_ground_report_strips_unstated_facts():
    q = "오송역 21호 선로전환기 전환 불능 장애 보고서 작성해줘. 10시 20분 발생, 수동 전환 후 운행 재개함"
    out = ground_report(FABRICATED, q, "F01")
    assert f"- 일시: {TODAY} 10:20경" in out and "- 장소: 오송역 21호 선로전환기" in out
    assert "- 피해: 확인 필요" in out  # "없음"은 사용자가 말하지 않음
    assert "수동 전환 후 운행 재개함" in out
    assert "기관사" not in out and "6명" not in out  # 매뉴얼 절차·지어낸 인원
    assert "작업 절차" not in out and "선로차단 요청" not in out  # 양식에 없는 ## 제목
    assert out.endswith("※ 경고: 텅레일 사이에 손을 넣지 않는다.")  # 매뉴얼 원문은 손대지 않음


def test_ground_report_time_and_empty_section():
    out = ground_report("# 제목\n## 1. 발생 개요\n- 일시: 2026. 10. 25. 05:59경\n## 2. 조치 현황\n- 즉시 정차함", "서울역 단전", "F01")
    assert "- 일시: 확인 필요" in out  # 말하지 않은 시각(작성 시점)
    assert out.endswith("## 2. 조치 현황\n- 확인 필요(작성자 기입)")
    # "7/8호차"를 7월 8일로 읽은 날짜, 양식에 없는 칸, 지어낸 경위 뒤에 남은 시각만의 줄
    out = ground_report(f"## 1. 사고 개요\n- 일시: 2026. 07. 08. 08:05경\n- SIV: 기동 정상\n## 2. 사고 경위\n"
                        f"- {TODAY} 08:05경 — 역무원이 승객을 구호함\n- {TODAY} 08:05경 — 기관사가 관제에 급보함",
                        "KTX 7/8호차 출입문 고장 08시 05분, 제동 시험 정상", "F02")
    assert "- 일시: 확인 필요" in out and "SIV" not in out
    assert out.endswith("## 2. 사고 경위\n- 확인 필요(작성자 기입)")
    assert ground_report(NOT_FOUND + " 상황을 알려 주세요.", "x", "F01").startswith(NOT_FOUND)


def _chunk(cid, text, no="2.1", src="synthetic/manuals/M03_신호.md"):
    return Chunk(chunk_id=cid, doc_id="d", source_file=src, section_no=no, section_title="전환 불능",
                 page_start=2, page_end=2, text=text)


def test_manual_section_merges_split_section_and_labels_md():
    md = manual_section([_chunk("a", "1) 관제 보고\n점검부위 | 기준"), _chunk("b", "점검부위 | 기준\n※ 경고: 손 금지")], 3)
    assert md.count("### 2.1 전환 불능 (M03) [1][2]") == 1 and md.count("점검부위 | 기준") == 1
    assert doc_loc("비상시조치.pdf", "2-23", 2) == "p.2-23" and doc_loc("synthetic/tables/error_codes.csv", None, 0) == "error_codes"


def test_save_report_fills_form_cells_tables_and_safe_name(tmp_path, monkeypatch):
    monkeypatch.setattr(report, "reports_dir", lambda: tmp_path)
    answer = ('# 레일 절손: 응급 "복구" 계획.\n## 1. 작업 개요\n- 작업 일시: 2026. 10. 26. 01:00경\n- 작업 구간: 경부선 123k500\n'
              "## 2. 안전대책\n- 확인 필요\n\n## 4. 매뉴얼상 조치 기준\n### 2.1 레일 절손 (M04) [1]\n"
              "부위 | 기준 | 비고\n레일 | 틈 50mm 이하\n※ 경고: 장대레일 틈 재측정")
    f = report.save_report(answer, [], now=datetime(2026, 10, 25, 9, 0), form="F04")
    files = {p.suffix: p for p in (tmp_path / f["id"]).iterdir()}
    assert files[".docx"].stem == "레일 절손  응급  복구  계획"  # 금지 문자 → 공백, 끝 점 제거
    doc = Document(files[".docx"])
    cells = {r.cells[0].text: r.cells[-1].text for t in doc.tables for r in t.rows}
    assert cells["작업일시"] == "2026. 10. 26. 01:00경" and cells["작업구간"] == "경부선 123k500" and cells["차단시간"] == ""
    assert any(t.rows[0].cells[0].text == "부위" and len(t.columns) == 3 for t in doc.tables)  # 'a | b' 줄 → Word 표
    md = files[".md"].read_text(encoding="utf-8")
    assert "※ 경고: 장대레일 틈 재측정" in md and "{{" not in md


def test_purge_and_path_guard(tmp_path, monkeypatch):
    monkeypatch.setattr(report, "reports_dir", lambda: tmp_path)
    old = tmp_path / ("a" * 32)
    old.mkdir()
    (old / "x.md").write_text("x", encoding="utf-8")
    t = time.time() - 8 * 86400
    os.utime(old, (t, t))
    report.save_report("# 새 보고서", [])
    assert not old.exists()
    assert report.report_path("../" + "a" * 29, "md") is None and report.report_path("A" * 32, "md") is None


class _LLM:
    def __init__(self, text):
        self.text = text

    def chat(self, messages, format=None):
        return self.text


def test_handover_drops_invented_cautions():
    from app.schemas import HandoverItem

    llm = _LLM("## 1. 인계 사항\n- 없음\n## 2. 진행 중 조치\n- 21호 수동 전환 중\n## 3. 주의 사항\n- 즉시 안전 경보를 발동함")
    md = report.handover_body(llm, [HandoverItem(question="레일 절손 응급 조치", answer="")], None, None, "21호 수동 전환 중")
    assert "- 레일 절손 응급 조치" in md  # 빈 인계 사항은 질문으로
    assert "- 21호 수동 전환 중" in md and "경보" not in md and md.endswith("## 3. 주의 사항\n- 없음")
