"""PDF(PyMuPDF)·Markdown → 페이지별 텍스트 블록 추출."""

import re
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

PAGE_LABEL_RE = re.compile(r"^·?\s*(\d{1,2}-\d{1,3})\s*·?$")
CAPTION_RE = re.compile(r"\[(그림|표)\s*(\d+-\d+)\]")


@dataclass
class Block:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str


@dataclass
class Page:
    number: int  # 1-based
    height: float
    blocks: list[Block]
    page_label: str | None = None
    captions: list[str] = field(default_factory=list)  # 예: ["그림 2-5", "표 2-1"]


def load_pdf(path: Path) -> list[Page]:
    pages: list[Page] = []
    with pymupdf.open(path) as doc:
        for p in doc:
            blocks = [
                Block(b[0], b[1], b[2], b[3], b[4])
                for b in p.get_text("blocks", sort=True)
                if b[6] == 0 and b[4].strip()  # 텍스트 블록만
            ]
            label = None
            for b in blocks:
                m = PAGE_LABEL_RE.match(b.text.strip())
                if m and (b.y0 > p.rect.height * 0.9):
                    label = m.group(1)
            caps = [f"{k} {n}" for b in blocks for k, n in CAPTION_RE.findall(b.text)]
            pages.append(Page(p.number + 1, p.rect.height, blocks, label, caps))
    return pages


MD_CHAPTER_RE = re.compile(r"^#\s+(\d{1,2})\s+(\S.*)$")  # '# 2 전차선' = 장
MD_TABLE_SEP_RE = re.compile(r"^\|?[\s:|-]*-{3,}[\s:|-]*$")
MD_PAGE_H = 1000.0  # 블록을 가운데(y=500)에 둬 머리글·꼬리글 판정에 걸리지 않게 한다


def md_line(line: str) -> str:
    """Markdown 한 줄을 읽기 좋은 평문으로. 표 구분줄은 빈 문자열, 표 행은 'a | b | c'."""
    t = line.strip()
    if not t or MD_TABLE_SEP_RE.match(t):
        return ""
    if t.startswith("|"):
        return " | ".join(c.strip() for c in t.strip("|").split("|") if c.strip())
    t = re.sub(r"^(#+|>)\s*", "", t)
    return t.replace("**", "").strip()


def load_markdown(path: Path) -> tuple[list[Page], dict[int, str]]:
    """'# N 장제목'마다 페이지(번호=장)를 새로 열고, 줄마다 블록 하나. 장 제목 dict도 돌려준다(parse_chapters 대신)."""
    pages: list[Page] = []
    chapters: dict[int, str] = {}
    cur = Page(0, MD_PAGE_H, [])  # 장 앞머리(제목·면책·개정이력)
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        m = MD_CHAPTER_RE.match(line.strip())
        if m:
            pages.append(cur)
            cur = Page(int(m.group(1)), MD_PAGE_H, [])
            chapters[int(m.group(1))] = m.group(2).strip()
            continue
        if t := md_line(line):
            cur.blocks.append(Block(0, 500, 1, 510, t))
    pages.append(cur)
    return [p for p in pages if p.blocks], chapters


def extract_figures(path: Path, out_dir: Path, pages_with_captions: set[int], dpi: int = 110) -> list[dict]:
    """VLM 단계 대비: 임베디드 이미지와, 그림·표 캡션이 있는 페이지 렌더링을 저장한다.

    이 PDF의 표 본문 상당수는 텍스트 레이어가 없는 벡터 그래픽이라 페이지 렌더링이 필요하다.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = path.stem
    saved: list[dict] = []
    with pymupdf.open(path) as doc:
        for p in doc:
            pno = p.number + 1
            for i, img in enumerate(p.get_images(full=True)):
                pix = pymupdf.Pixmap(doc, img[0])
                if pix.width < 80 or pix.height < 80:  # 아이콘·장식 제외
                    continue
                if pix.n - pix.alpha >= 4:  # CMYK → RGB
                    pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
                f = out_dir / f"{stem}_p{pno:03d}_img{i}.png"
                pix.save(f)
                saved.append({"file": f.name, "page": pno, "kind": "embedded"})
            if pno in pages_with_captions:
                f = out_dir / f"{stem}_p{pno:03d}_page.png"
                p.get_pixmap(dpi=dpi).save(f)
                saved.append({"file": f.name, "page": pno, "kind": "page_render"})
    return saved


def _lines_page(lines: list[str]) -> list[Page]:
    """줄(문단)마다 블록 하나인 한 페이지. 일반 문서(docx·txt)는 쪽 개념이 없어 1쪽으로 둔다."""
    return [Page(1, MD_PAGE_H, [Block(0, 500, 1, 510, t) for ln in lines if (t := ln.strip())])]


def load_text(path: Path) -> list[Page]:
    return _lines_page(path.read_text(encoding="utf-8-sig", errors="replace").splitlines())


def load_docx(path: Path) -> list[Page]:
    """Word 문서: 문단과 표를 문서 순서대로. 표 행은 '칸 | 칸'으로."""
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = Document(path)
    lines = []
    for el in doc.element.body.iterchildren():
        if el.tag.endswith("}p"):
            lines.append(Paragraph(el, doc).text)
        elif el.tag.endswith("}tbl"):
            for row in Table(el, doc).rows:
                cells = list(dict.fromkeys(c.text.strip() for c in row.cells))  # 병합 셀은 한 번만
                lines.append(" | ".join(c for c in cells if c))
    return _lines_page(lines)
