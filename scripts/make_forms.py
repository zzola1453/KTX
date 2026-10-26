"""가상 한국철도공사 문서 양식 5종(Data/raw/synthetic/forms/*.docx + 미리보기 .md)을 만든다.

자리표시자 {{제목}} {{보고일시}} {{본문}}과 본문 양식 칸 이름({{작업 일시}} 등, prompts.FORMS 골격의 "- 이름:")은 app.generation.report.fill_template 규칙을 따른다
({{본문}}은 단독 문단 하나, 각 자리표시자는 run 하나 안에).
실행: python scripts/make_forms.py
"""

import sys
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Emu, Pt, RGBColor

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.generation.report import docx_to_markdown  # noqa: E402

OUT = ROOT / "Data" / "raw" / "synthetic" / "forms"


def new_doc() -> Document:
    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name, normal.font.size = "맑은 고딕", Pt(10.5)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), "맑은 고딕")
    for s in doc.sections:  # report_template.docx와 같은 여백
        s.left_margin = s.right_margin = s.top_margin = s.bottom_margin = Emu(720090)
    doc.add_paragraph().add_run("한국철도공사").bold = True
    doc.paragraphs[0].runs[0].font.size = Pt(11)
    return doc


def table(doc, rows):
    t = doc.add_table(rows=len(rows), cols=len(rows[0]))
    t.style = "Table Grid"
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            t.cell(r, c).text = text
    doc.add_paragraph()
    return t


def approval(doc, roles):
    """결재란: 첫 칸 '결재'를 두 줄 세로 병합."""
    t = table(doc, [["결재", *roles], [""] * (len(roles) + 1)])
    t.cell(0, 0).merge(t.cell(1, 0)).text = "결재"


def title(doc, text):
    doc.add_paragraph(text, style="Title").alignment = WD_ALIGN_PARAGRAPH.CENTER


def heading(doc, text):
    doc.add_paragraph().add_run(text).bold = True


def finish(doc, name):
    doc.add_paragraph()
    run = doc.add_paragraph().add_run("※ 임의 생성(가상) 양식")
    run.font.size, run.font.color.rgb = Pt(9), RGBColor(0x80, 0x80, 0x80)
    doc.save(OUT / f"{name}.docx")
    (OUT / f"{name}.md").write_text(docx_to_markdown(doc), encoding="utf-8")


def f01():
    doc = new_doc()
    approval(doc, ["담당", "팀장", "사업소장"])
    title(doc, "{{제목}}")
    table(doc, [["문서번호", ""], ["보고일시", "{{보고일시}}"], ["보고부서", ""], ["보고자", ""]])
    doc.add_paragraph("{{본문}}")
    finish(doc, "F01_장애보고서")


def f02():
    doc = new_doc()
    title(doc, "사고 경위서")
    table(doc, [["제목", "{{제목}}"], ["작성일시", "{{보고일시}}"]])
    doc.add_paragraph("{{본문}}")  # 사고 개요·경위·육하원칙은 본문 골격(prompts.FORMS["F02"])이 쓴다
    doc.add_paragraph()
    doc.add_paragraph("위 내용은 사실과 다름없음을 확인합니다.")
    doc.add_paragraph("작성자 소속:                    성명:                    (서명)")
    finish(doc, "F02_사고경위서")


def f03():
    doc = new_doc()
    approval(doc, ["점검자", "검수자", "팀장"])
    title(doc, "일일점검일지")
    table(doc, [["점검일자", "{{보고일시}}", "편성번호", "{{점검 대상}}"], ["점검자", "", "점검구분", "출고 전 / 일상"]])
    heading(doc, "{{제목}}")
    doc.add_paragraph("{{본문}}")
    heading(doc, "특이사항")
    table(doc, [[""]])
    doc.add_paragraph("확인자:                    (서명)")
    finish(doc, "F03_일일점검일지")


def f04():
    doc = new_doc()
    approval(doc, ["작업책임자", "시설팀장", "관제 승인"])
    title(doc, "선로작업계획서")
    table(doc, [
        ["작업명", "{{제목}}"], ["작성일시", "{{보고일시}}"], ["작업일시", "{{작업 일시}}"], ["작업구간", "{{작업 구간}}"],
        ["차단시간", "{{차단 시간}}"], ["작업책임자", "{{작업책임자}}"], ["열차감시원", "{{배치 인원·위치}}"],
    ])
    heading(doc, "작업 내용 및 안전대책")
    doc.add_paragraph("{{본문}}")
    heading(doc, "승인")
    table(doc, [["승인자", "", "승인일시", ""], ["승인번호", "", "서명", ""]])
    finish(doc, "F04_선로작업계획서")


def f05():
    doc = new_doc()
    title(doc, "교대 인수인계서")
    table(doc, [["근무일시", "{{보고일시}}"], ["인계자", "{{인계자}}"], ["인수자", "{{인수자}}"]])
    heading(doc, "{{제목}}")
    doc.add_paragraph("{{본문}}")
    heading(doc, "서명")
    table(doc, [["인계자", "(서명)", "인수자", "(서명)"]])
    finish(doc, "F05_교대인수인계서")


def f06():
    doc = new_doc()
    approval(doc, ["담당", "차장", "부장"])
    title(doc, "실정보고서")
    table(doc, [["건명", "{{제목}}"], ["보고일시", "{{보고일시}}"], ["보고부서", ""], ["보고자", ""]])
    doc.add_paragraph("{{본문}}")  # 견적 검토 결과(app.services.estimate.report_markdown)가 들어간다
    heading(doc, "첨부")
    doc.add_paragraph("1. 업체 견적서 1부.  2. 품셈 기준 산출 내역 1부.  끝.")
    finish(doc, "F06_실정보고서")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for make in (f01, f02, f03, f04, f05, f06):
        make()
    print(f"양식 6종 → {OUT}")
