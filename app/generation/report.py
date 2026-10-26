"""보고서 답변(route kind="report")을 코레일 양식 .docx와 .md로 저장한다.

양식은 Data/raw/synthetic/forms/F0x_*.docx (F01 장애보고서 … F05 교대인수인계서, 없으면 app/templates/report_template.docx).
결재란·문서번호·보고일시 등은 양식에 있다. Word로 직접 고치면 되고,
자리표시자 {{제목}} {{보고일시}} {{본문}}만 지키면 된다. {{본문}}이 있는 문단 자리에 답변 Markdown이 들어간다.
.md(웹 미리보기에도 쓰임)는 채운 .docx를 다시 Markdown으로 옮겨 만들어 두 파일 내용이 항상 같다.
파일은 Data/using/reports/<id>/<제목>.{md,docx}에 두고 GET /reports/<id>/<ext>로 내려준다.
"""

import io
import re
import shutil
import time
import uuid
from datetime import datetime
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.config import get_settings
from app.generation.chat import CITE_RE, cite_numbers
from app.generation.prompts import _MANUAL_HEAD_RE as MANUAL_HEAD_RE
from app.generation.prompts import FORMS, HANDOVER_PROMPT, ground_report, now_label
from app.schemas import Source

TEMPLATE = Path(__file__).resolve().parent.parent / "templates" / "report_template.docx"
KEEP_DAYS = 7  # ponytail: 서버 PC 디스크에 쌓이지 않게 저장할 때마다 오래된 보고서를 지운다. 보관 정책이 생기면 설정으로
ID_RE = re.compile(r"[0-9a-f]{32}")


def reports_dir() -> Path:
    return get_settings().using_dir / "reports"


def report_body(answer: str, sources: list[Source]) -> str:
    """답변에서 제목 줄을 빼고(양식 제목 칸으로 감) 인용을 정리한 뒤 '참고 근거'를 붙인다."""
    # 모델이 붙인 "※ 현장 규정…" 문구만 뺀다. 매뉴얼 원문(매뉴얼상 조치 기준)의 "※ 경고" 줄은 안전 정보라 남긴다
    m = MANUAL_HEAD_RE.search(answer)
    head, tail = (answer[: m.start()], answer[m.start():]) if m else (answer, "")
    lines = [l for l in head.strip().splitlines() if not l.startswith("# ") and not l.strip().startswith("※")]
    body = ("\n".join(lines) + "\n\n" + tail).strip()
    # 7b는 근거 안의 세부 항목을 [2-1]처럼 붙인다. 파일에는 '참고 근거' 목록에 있는 번호만 [n]으로 남긴다
    valid = {s.ref for s in sources}
    body = CITE_RE.sub(lambda m: "".join(f"[{n}]" for n in sorted(cite_numbers(m[0]) & valid)), body)
    refs = [
        f"[{s.ref}] {' '.join(x for x in (s.section_no, s.section_title) if x) or '(섹션 미상)'}"
        f" — {s.source_file} p.{s.page_label or s.page_start}"
        for s in sources
    ]
    if refs:
        body += "\n\n## 참고 근거\n" + "\n".join(refs)
    return body


def _add_runs(p: Paragraph, text: str) -> None:
    for i, part in enumerate(re.split(r"\*\*(.+?)\*\*", text)):
        if part:
            p.add_run(part).bold = i % 2 == 1


def _para_before(anchor: Paragraph, style: str | None) -> Paragraph:
    try:
        return anchor.insert_paragraph_before(style=style)
    except KeyError:  # 교체한 양식에 해당 스타일이 없으면 기본 스타일로
        return anchor.insert_paragraph_before()


def shade(cell, fill: str = "D9D9D9") -> None:
    """표 칸 회색 바탕 (공문서 표의 칸 이름·머리 행)."""
    shd = OxmlElement("w:shd")
    for k, v in (("val", "clear"), ("color", "auto"), ("fill", fill)):
        shd.set(qn(f"w:{k}"), v)
    cell._tc.get_or_add_tcPr().insert_element_before(shd, "w:noWrap", "w:tcMar", "w:textDirection", "w:tcFitText", "w:vAlign", "w:hideMark")


def _table_before(anchor: Paragraph, rows: list[list[str]]) -> None:
    """매뉴얼 원문의 'a | b | c' 표 줄 → Word 표. 칸이 모자란 줄(비고 없음)은 빈칸."""
    t = anchor.part.document.add_table(rows=len(rows), cols=max(len(r) for r in rows))
    try:
        t.style = "Table Grid"
    except (KeyError, ValueError):  # 교체한 양식에 표 스타일이 없으면 기본
        pass
    for i, row in enumerate(rows):
        for j, text in enumerate(row):
            t.cell(i, j).text = text
            if i == 0:  # 머리 행
                shade(t.cell(i, j))
                for r in t.cell(i, j).paragraphs[0].runs:
                    r.bold = True
    anchor._p.addprevious(t._tbl)


def _insert_markdown(anchor: Paragraph, md: str) -> None:
    """anchor 문단 앞에 Markdown(제목·번호/글머리 목록·굵게·'a | b' 표)을 넣는다. 링크 등은 글자 그대로."""
    table: list[list[str]] = []
    for raw in md.splitlines() + [""]:
        line = raw.rstrip()
        if table and re.fullmatch(r"\s*\|?[\s|:-]*-[\s|:-]*\|?", line):  # Markdown 표의 |---|---| 구분 줄
            continue
        if " | " in line and not line.lstrip().startswith(("#", "-", "*")):
            if not re.fullmatch(r"[\s|:-]+", line):  # |---| 구분 줄은 건너뜀
                table.append([c.strip() for c in line.strip().strip("|").split(" | ")])
            continue
        if len(table) > 1:
            _table_before(anchor, table)
        elif table:
            _add_runs(_para_before(anchor, None), " | ".join(table[0]))
        table = []
        if not line.strip():
            continue
        if m := re.match(r"^(#{1,3})\s+(.*)", line):
            _add_runs(_para_before(anchor, f"Heading {len(m[1]) - 1 or 1}"), m[2])
        elif m := re.match(r"^\s*[-*•·]\s+(.*)", line):
            _add_runs(_para_before(anchor, "List Bullet"), m[1])
        elif re.match(r"^\s*\d+[.)]\s+", line):
            # 'List Number' 스타일은 문서 전체에서 번호가 이어지므로 번호를 글자로 둔다
            p = _para_before(anchor, None)
            p.paragraph_format.left_indent = Pt(18 + (len(line) - len(line.lstrip())) * 4)
            _add_runs(p, line.strip())
        else:
            _add_runs(_para_before(anchor, None), line.strip())


def _all_paragraphs(doc):
    yield from doc.paragraphs
    for t in doc.tables:
        for row in t.rows:
            for cell in row.cells:
                yield from cell.paragraphs


def template_for(form: str | None) -> Path:
    """양식 코드 → docx. 자료실 양식(Data/raw/synthetic/forms)이 없으면 기본 양식."""
    hit = next(iter(sorted((get_settings().raw_dir / "synthetic" / "forms").glob(f"{form or 'F01'}_*.docx"))), None)
    return hit or TEMPLATE


def fill_template(fields: dict[str, str], body_md: str, template: Path = TEMPLATE) -> Document:
    doc = Document(template)
    anchor = None
    for p in _all_paragraphs(doc):
        if "{{본문}}" in p.text:
            anchor = p
        elif "{{" in p.text:
            text = p.text
            for k, v in fields.items():
                text = text.replace(f"{{{{{k}}}}}", v)
            text = re.sub(r"\{\{[^{}]+\}\}", "", text)  # 이 보고서에 값이 없는 칸(예: 채팅으로 만든 F05의 인계자)은 비운다
            # ponytail: 문단 전체를 첫 run 서식으로 다시 쓴다. 자리표시자 앞뒤에 서식을 섞으면 그 서식은 사라짐
            for r in p.runs[1:]:
                r._r.getparent().remove(r._r)
            p.runs[0].text = text
    if anchor is None:
        anchor = doc.add_paragraph()
    _insert_markdown(anchor, body_md)
    anchor._p.getparent().remove(anchor._p)
    return doc


def docx_to_markdown(doc) -> str:
    """채운 양식을 Markdown으로 (웹 미리보기·.md 다운로드용). 표는 Markdown 표, 병합 셀은 한 번만."""
    out = []
    for el in doc.element.body.iterchildren():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "p":
            p = Paragraph(el, doc)
            text, style = p.text.strip(), p.style.name if p.style is not None else ""
            if not text:
                continue
            if style == "Title":
                out.append(f"# {text}")
            elif m := re.match(r"Heading (\d)", style):
                out.append(f"{'#' * (int(m[1]) + 1)} {text}")
            elif style == "List Bullet":
                out.append(f"- {text}")
            else:
                out.append(text)
        elif tag == "tbl":
            rows, above = [], set()
            for row in Table(el, doc).rows:
                cells, seen = [], set()
                for c in row.cells:
                    if c._tc in seen:  # 가로 병합: 한 칸만
                        continue
                    seen.add(c._tc)
                    # 세로 병합: 윗줄에서 이미 쓴 셀이면 빈칸 (결재란의 '결재')
                    cells.append(" " if c._tc in above else c.text.strip().replace("\n", " ") or " ")
                above = seen
                rows.append(cells)
            width = max(len(r) for r in rows)
            rows = [r + [" "] * (width - len(r)) for r in rows]
            out.append("\n".join([f"| {' | '.join(rows[0])} |", "|" + "---|" * width] + [f"| {' | '.join(r)} |" for r in rows[1:]]))
        out.append("")
    return "\n".join(out).strip() + "\n"


def _purge_old(root: Path) -> None:
    cutoff = time.time() - KEEP_DAYS * 86400
    for d in root.iterdir():
        if d.is_dir() and d.stat().st_mtime < cutoff:
            shutil.rmtree(d, ignore_errors=True)


def save_report(
    answer: str, sources: list[Source], now: datetime | None = None, form: str | None = None, fields: dict | None = None
) -> dict:
    """반환값 {id, title}은 응답의 file 필드로 나가 웹 UI가 미리보기·다운로드 카드를 그린다."""
    m = re.search(r"^#\s+(.+)$", answer, re.M)
    title = m[1].strip() if m else FORMS.get(form or "F01", FORMS["F01"])[0]
    # 본문의 "- 작업 일시: …" 같은 양식 칸 → 양식 머리 표의 {{작업 일시}} (F03 편성번호, F04 작업일시·구간·감시원 등)
    mh = MANUAL_HEAD_RE.search(answer)
    head = answer[: mh.start()] if mh else answer
    parsed = {k.strip(): v.strip() for k, v in re.findall(r"^\s*[-*]\s*([^:\n\d][^:\n]{0,19}?)\s*:\s*(.+)$", head, re.M)}
    doc = fill_template(
        {**parsed, "제목": title, "보고일시": now_label(now), **(fields or {})}, report_body(answer, sources), template_for(form)
    )
    buf = io.BytesIO()
    doc.save(buf)

    root = reports_dir()
    root.mkdir(parents=True, exist_ok=True)
    _purge_old(root)
    rid = uuid.uuid4().hex
    # Windows 파일명 금지 문자·제어 문자, 끝의 점·공백(Windows가 지워 파일 이름이 달라짐)
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", title)[:80].strip(" .") or "보고서"
    (root / rid).mkdir()
    (root / rid / f"{name}.docx").write_bytes(buf.getvalue())
    (root / rid / f"{name}.md").write_text(docx_to_markdown(doc), encoding="utf-8")
    return {"id": rid, "title": title}


def report_path(rid: str, ext: str) -> Path | None:
    if not ID_RE.fullmatch(rid):  # 경로 조작 방지
        return None
    return next((reports_dir() / rid).glob(f"*.{ext}"), None)


def handover_body(llm, items, from_user: str | None, to_user: str | None, note: str | None) -> str:
    """근무 중 질문·답변 → 인계 사항/진행 중 조치/주의 사항 (LLM 요약). LLM이 안 되면 질문 목록을 그대로 인계 사항으로."""
    # 50건 × 긴 답변이면 num_ctx(8192)를 넘어 Ollama가 앞(시스템 프롬프트)을 잘라낸다. 기록 전체를 약 6000자로 맞춘다
    per = max(200, 6000 // len(items))
    log_text = "\n\n".join(f"질문: {it.question[:300]}\n답변: {it.answer[:per] or '(없음)'}" for it in items)
    if note:
        log_text += f"\n\n인계자 메모: {note}"
    try:
        body = llm.chat([{"role": "system", "content": HANDOVER_PROMPT}, {"role": "user", "content": log_text}]).strip()
        if "## " not in body:
            raise ValueError("형식 불일치")
        # 진행 중 조치·주의 사항에서 기록에 없는 문장(지어낸 경보·대응 등)을 걷어낸다. 빈 칸은 '없음'.
        # 인계 사항은 질문 요약이라 그대로 둔다(빈 답변이면 7b가 프롬프트 예시를 베끼기도 해 아래에서 질문 목록으로 메운다)
        cut = body.find("## 2.")
        if cut > 0:
            rest = ground_report(body[cut:], log_text, "F05").replace("- 확인 필요(작성자 기입)", "- 없음")
            body = body[:cut] + rest
        if "## 1. 인계 사항\n- 없음" in body:  # 인계 사항까지 비면 질문 목록이라도 남긴다
            body = body.replace("- 없음", "\n".join(f"- {it.question[:100]}" for it in items), 1)
    except Exception:  # noqa: BLE001 — 인수인계서는 요약이 없어도 만들어져야 한다
        body = "## 1. 인계 사항\n" + "\n".join(f"- {it.question}" for it in items)
        body += "\n## 2. 진행 중 조치\n- 확인 필요\n## 3. 주의 사항\n" + (f"- {note}" if note else "- 확인 필요")
    return body


def save_handover(llm, items, from_user=None, to_user=None, note=None, now: datetime | None = None) -> dict:
    title = f"교대 인수인계 ({(now or datetime.now()):%Y. %m. %d.})"
    people = {"인계자": from_user or "확인 필요", "인수자": to_user or "확인 필요"}
    return save_report(f"# {title}\n" + handover_body(llm, items, from_user, to_user, note), [], now=now, form="F05", fields=people)


