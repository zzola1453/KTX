"""가상 한국철도공사 문서 양식 7종(공문서 모양)과 기본 양식 app/templates/report_template.docx(Data/raw/synthetic/forms/*.docx + 미리보기 .md)을 만든다.

자리표시자 {{제목}} {{보고일시}} {{본문}}과 본문 양식 칸 이름({{작업 일시}} 등, prompts.FORMS 골격의 "- 이름:")은 app.generation.report.fill_template 규칙을 따른다
({{본문}}은 단독 문단 하나, 각 자리표시자는 run 하나 안에).
실행: python scripts/make_forms.py
"""

import sys
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.generation.report import TEMPLATE, docx_to_markdown, shade  # noqa: E402

OUT = ROOT / "Data" / "raw" / "synthetic" / "forms"
# 공공기관 보고서 관행: 제목 HY헤드라인M, 본문 휴먼명조(한컴오피스 글꼴), 표 맑은 고딕. 글꼴이 없는 PC에선 Word가 비슷한 한글 글꼴로 바꿔 보여 준다
HEAD, BODY, CELL = "HY헤드라인M", "휴먼명조", "맑은 고딕"


def set_font(style, name, size=None, bold=None):
    style.font.name = name
    rf = style.element.get_or_add_rPr().get_or_add_rFonts()
    rf.set(qn("w:eastAsia"), name)
    for a in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):  # 테마 글꼴이 이름보다 우선하므로 지운다
        rf.attrib.pop(qn(a), None)
    if size:
        style.font.size = Pt(size)
    if bold is not None:
        style.font.bold = bold
    style.font.color.rgb = RGBColor(0, 0, 0)


def run_font(run, name, size, bold=None):
    run.font.name, run.font.size, run.font.bold = name, Pt(size), bold
    run._r.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), name)


def title_border(style):
    """제목 위 굵은 선·아래 가는 선 (정부 보고서 제목 모양)."""
    pPr = style.element.get_or_add_pPr()
    for old in pPr.findall(qn("w:pBdr")):
        pPr.remove(old)
    bdr = OxmlElement("w:pBdr")
    for side, sz in (("top", 24), ("bottom", 6)):
        e = OxmlElement(f"w:{side}")
        for k, v in (("val", "single"), ("sz", str(sz)), ("space", "6"), ("color", "000000")):
            e.set(qn(f"w:{k}"), v)
        bdr.append(e)
    pPr.insert_element_before(bdr, "w:shd", "w:tabs", "w:spacing", "w:ind", "w:jc", "w:rPr")


def bullet_glyph(doc, glyph="○"):
    """List Bullet 글머리 •(Symbol 글꼴) → ○ (공문서 항목 기호)."""
    num_id = doc.styles["List Bullet"].element.pPr.numPr.numId.val
    numbering = doc.part.numbering_part.element
    abs_id = numbering.num_having_numId(num_id).abstractNumId.val
    lvl = numbering.xpath(f'w:abstractNum[@w:abstractNumId="{abs_id}"]/w:lvl[@w:ilvl="0"]')[0]
    lvl.find(qn("w:lvlText")).set(qn("w:val"), glyph)
    rf = lvl.find(f"{qn('w:rPr')}/{qn('w:rFonts')}")
    if rf is not None:
        for a in ("w:ascii", "w:hAnsi", "w:eastAsia"):
            rf.set(qn(a), BODY)


def page_number(doc):
    p = doc.sections[0].footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run("- ")
    fld, r, t = OxmlElement("w:fldSimple"), OxmlElement("w:r"), OxmlElement("w:t")
    fld.set(qn("w:instr"), "PAGE")
    t.text = "1"
    r.append(t)
    fld.append(r)
    p._p.append(fld)
    p.add_run(" -")


def new_doc() -> Document:
    doc = Document()
    st = doc.styles
    set_font(st["Normal"], BODY, 12)
    st["Normal"].paragraph_format.line_spacing = 1.3
    st["Normal"].paragraph_format.space_after = Pt(4)
    set_font(st["Title"], HEAD, 20)
    tf = st["Title"].paragraph_format
    tf.alignment, tf.space_before, tf.space_after = WD_ALIGN_PARAGRAPH.CENTER, Pt(12), Pt(12)
    title_border(st["Title"])
    for name, font, size in (("Heading 1", HEAD, 14), ("Heading 2", BODY, 13), ("Heading 3", BODY, 12)):
        set_font(st[name], font, size, bold=font == BODY)
        st[name].paragraph_format.space_before, st[name].paragraph_format.space_after = Pt(12), Pt(4)
    bullet_glyph(doc)
    for s in doc.sections:  # A4, 공문서 여백(위 30·아래 15·왼쪽 20·오른쪽 15mm)
        s.page_width, s.page_height = Mm(210), Mm(297)
        s.top_margin, s.bottom_margin, s.left_margin, s.right_margin = Mm(30), Mm(15), Mm(20), Mm(15)
    page_number(doc)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run_font(p.add_run("한국철도공사"), HEAD, 16)
    return doc


def table(doc, rows, labels=True, head=False):
    """labels: 짝수 열(0, 2…)이 칸 이름 / head: 첫 행이 칸 이름. 칸 이름은 회색 바탕·굵게·가운데."""
    t = doc.add_table(rows=len(rows), cols=len(rows[0]))
    t.style = "Table Grid"
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            cell = t.cell(r, c)
            cell.text = text
            label = (head and r == 0) or (labels and not head and c % 2 == 0 and len(row) > 1)
            for par in cell.paragraphs:
                for run in par.runs:
                    run_font(run, CELL, 10.5, label or None)
                if label:
                    par.alignment = WD_ALIGN_PARAGRAPH.CENTER
            if label:
                shade(cell)
    if labels and not head and len(rows[0]) > 1:  # 칸 이름 열은 좁게, 값 열이 나머지(본문 폭 175mm)
        n = len(rows[0])
        for row in t.rows:
            for c, cell in enumerate(row.cells):
                cell.width = Mm(28) if c % 2 == 0 else Mm((175 - 28 * ((n + 1) // 2)) / (n // 2))
    doc.add_paragraph()
    return t


def approval(doc, roles):
    """결재란(오른쪽 정렬): 첫 칸 '결재'를 두 줄 세로 병합, 서명 칸은 높게."""
    t = table(doc, [["결재", *roles], [""] * (len(roles) + 1)], head=True)
    t.alignment = WD_TABLE_ALIGNMENT.RIGHT
    t.rows[1].height = Mm(15)
    for row in t.rows:
        for cell in row.cells:
            cell.width = Mm(22)
    t.cell(0, 0).merge(t.cell(1, 0))


def title(doc, text):
    doc.add_paragraph(text, style="Title").alignment = WD_ALIGN_PARAGRAPH.CENTER


def heading(doc, text):
    doc.add_paragraph(text, style="Heading 1")


def end_mark(doc):
    doc.add_paragraph("끝.").alignment = WD_ALIGN_PARAGRAPH.RIGHT


def note(doc, text):
    doc.add_paragraph()
    run = doc.add_paragraph().add_run(text)
    run.font.size, run.font.color.rgb = Pt(9), RGBColor(0x80, 0x80, 0x80)


def finish(doc, name):
    note(doc, "※ 임의 생성(가상) 양식")
    doc.save(OUT / f"{name}.docx")
    (OUT / f"{name}.md").write_text(docx_to_markdown(doc), encoding="utf-8")


def f01():
    doc = new_doc()
    approval(doc, ["담당", "팀장", "사업소장"])
    title(doc, "{{제목}}")
    table(doc, [["문서번호", ""], ["보고일시", "{{보고일시}}"], ["보고부서", ""], ["보고자", ""]])
    doc.add_paragraph("{{본문}}")
    end_mark(doc)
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
    table(doc, [[""]], labels=False)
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
    doc.add_paragraph("붙임  1. 업체 견적서 1부.")
    doc.add_paragraph("      2. 품셈 기준 산출 내역 1부.  끝.")
    finish(doc, "F06_실정보고서")


def f07():
    doc = new_doc()
    approval(doc, ["작성", "관리감독자", "사업소장"])
    title(doc, "아침 안전교육 브리핑")
    table(doc, [
        ["관리번호", "{{관리번호}}", "교육일시", "{{보고일시}}"], ["작업장소", "{{작업장소}}", "관리감독자", "{{관리감독자}}"],
        ["작업명", "{{제목}}"],
    ])
    doc.add_paragraph("{{본문}}")  # 검토 결과(app.briefing.outputs.briefing_markdown)가 들어간다
    heading(doc, "교육 확인")
    table(doc, [["교육자", "(서명)", "교육 인원", "명"], ["교육 시간", "  :   ~   :  ", "교육 장소", ""]])
    heading(doc, "교육 참석자 확인")  # 교육일지로 바로 쓰게 참석자가 직접 서명 (20명)
    head = ["번호", "소속", "성명", "서명"] * 2
    table(doc, [head] + [[str(i), "", "", "", str(i + 10), "", "", ""] for i in range(1, 11)], labels=False, head=True)
    note(doc, "※ '작업순서 · 안전조치 검토'의 AI 참고 의견은 근거 자료에 묶여 있지 않습니다. 관리감독자가 확인한 뒤 반영하십시오.")
    finish(doc, "F07_안전교육브리핑")


def default():
    """양식 코드가 없는 보고서(F00 검토보고서 등)나 자료실 양식이 없을 때 쓰는 기본 양식."""
    doc = new_doc()
    approval(doc, ["담당", "팀장", "처장", "본부장"])
    title(doc, "{{제목}}")
    table(doc, [["문서번호", "", "보고일시", "{{보고일시}}"], ["보고부서", "", "보고자", ""]])
    doc.add_paragraph("{{본문}}")
    end_mark(doc)
    note(doc, "※ 본 보고서는 코레일챗이 사내 매뉴얼을 근거로 작성한 초안입니다. 사실관계와 조치 현황은 작성자가 확인·보완하고, 현장 규정과 관제 지시를 우선하십시오.")
    doc.save(TEMPLATE)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for make in (f01, f02, f03, f04, f05, f06, f07, default):
        make()
    print(f"양식 7종 → {OUT}, 기본 양식 → {TEMPLATE}")
