"""번호 제목(1.1 / 2.3.4 / 2.3.4.3) 기준 섹션 청킹.

- 블록 단위로 제목을 감지하고, 제목 번호가 문서 순서상 역행하면(목차·장 표지 반복, 본문 속 '5.0 이상') 제목으로 보지 않는다.
- 항목 기호로 시작하지 않는 블록은 앞 문단의 이어지는 줄로 보고 합친다(들여쓰기 줄이 별도 블록으로 떨어지는 문제).
- 긴 섹션은 문단 경계에서 MAX_CHARS 이하로 나누고, 마지막 문단을 겹쳐 문맥을 잇는다.
"""

import posixpath
import re
from dataclasses import dataclass, field

from app.ingest.cleaner import clean_block_text, find_running_headers, is_noise
from pathlib import Path

from app.ingest.loader import CAPTION_RE, Page, load_markdown
from app.schemas import Chunk

HEADING_RE = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){1,3})\s+(\S.{0,60})$")
CHAPTER_ONLY_RE = re.compile(r"^\d{1,2}장$")
CHAPTER_RE = re.compile(r"(\d{1,2})장\s+([^\t\n…]+?)\s*(?:\t|\n|$)")
ITEM_RE = re.compile(r"^(\(\d+\)|\d+\)|[①-⑳]|[❶-❿]|[가-하]\.|[•·▪■□○●◦※\-–]|주\)|\[(그림|표))")
ORGS = ("한국철도공사", "서울교통공사")
MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)[^)]*\)")

MAX_CHARS = 1000
OVERLAP_MAX = 300


@dataclass
class Section:
    number: tuple[int, ...]
    title: str
    path: str
    org: str
    paragraphs: list[tuple[str, int, str | None]] = field(default_factory=list)  # (text, page, page_label)


def _num(s: str) -> tuple[int, ...]:
    return tuple(int(x) for x in s.split("."))


def parse_chapters(pages: list[Page]) -> dict[int, str]:
    """목차의 'N장 제목'에서 장 제목을 얻는다."""
    chapters: dict[int, str] = {}
    for p in pages[:10]:
        for b in p.blocks:
            for n, title in CHAPTER_RE.findall(b.text):
                chapters.setdefault(int(n), title.strip())
    return chapters


class SectionTracker:
    def __init__(self, chapters: dict[int, str]):
        self.chapters = chapters
        self.current: tuple[int, ...] = (0,)
        self.titles: dict[tuple[int, ...], str] = {}

    def accept(self, number: tuple[int, ...]) -> bool:
        if self.current == (0,):
            return len(number) == 2  # 첫 제목: 몇 장이든 x.y 로 시작 (발췌본 대응)
        if number <= self.current and number != self.current[: len(number)]:
            return False  # 역행
        if number[0] not in (self.current[0], self.current[0] + 1):
            return False  # 장 번호 건너뜀 (본문 속 숫자)
        if number[0] == self.current[0] + 1 and self.current[0] != 0 and len(number) > 2:
            return False  # 새 장은 x.y 부터 시작해야 함
        return True

    def enter(self, number: tuple[int, ...], title: str) -> Section:
        self.current = number
        self.titles[number] = title
        # 상위 제목은 이미 본 것만 경로에 넣는다
        parts = [f"{number[0]}장 {self.chapters.get(number[0], '')}".strip()]
        for d in range(2, len(number) + 1):
            key = number[:d]
            if key in self.titles:
                parts.append(f"{'.'.join(map(str, key))} {self.titles[key]}")
        path = " > ".join(parts)
        org = next((o for o in ORGS if o in path), "공통")
        return Section(number, title, path, org)


def is_front_matter(page: Page) -> bool:
    """표지·목차·장 표지 페이지. 장 표지에는 하위 절 제목이 미리 나열돼 있어 섹션 순서를 흐트러뜨린다."""
    texts = {b.text.strip() for b in page.blocks}
    return bool(texts & {"목차", "CONTENTS"}) or any(CHAPTER_ONLY_RE.match(t) for t in texts) or "발간등록번호" in " ".join(texts)


def build_sections(
    pages: list[Page], chapters: dict[int, str] | None = None, merge_wraps: bool = True, max_depth: int | None = None
) -> list[Section]:
    """merge_wraps=False: 블록 경계가 실제 문단 경계인 입력(Markdown)은 이어 붙이지 않는다.
    max_depth=2: 더 깊은 제목(### 2.1.1 현상)은 새 섹션을 열지 않고 상위 섹션(2.1)의 문단으로 넣는다.
    본문 없이 하위 제목만 있는 '## 2.2'가 통째로 빠지고 현상·조치가 50자짜리 조각으로 갈라지는 것을 막는다."""
    headers = find_running_headers(pages)
    tracker = SectionTracker(parse_chapters(pages) if chapters is None else chapters)
    preface = Section((0,), "", "", "공통")
    sections: list[Section] = [preface]

    for page in pages:
        if is_front_matter(page):
            continue
        for b in page.blocks:
            if is_noise(b.text, b.y0, page, headers):
                continue
            raw_lines = [ln for ln in b.text.strip().split("\n") if ln.strip()]
            text = clean_block_text(b.text)
            if not text:
                continue
            m = HEADING_RE.match(text) if len(raw_lines) == 1 else None
            if m and tracker.accept(_num(m.group(1))):
                num = _num(m.group(1))
                if max_depth and len(num) > max_depth and sections[-1].number == num[:max_depth]:
                    tracker.current = num  # 순서 판정(역행 감지)은 하위 번호까지 따라간다
                    sections[-1].paragraphs.append((text, page.number, page.page_label))
                    continue
                sections.append(tracker.enter(num, m.group(2).strip()))
                continue
            sec = sections[-1]
            if merge_wraps and sec.paragraphs and not ITEM_RE.match(text) and not sec.paragraphs[-1][0].endswith((".", ":")):
                prev_text, prev_page, prev_label = sec.paragraphs[-1]
                # 한글-한글 경계는 단어 중간에서 끊긴 경우가 많아 붙이고, 그 외엔 공백으로 잇는다
                sep = "" if re.search(r"[가-힣]$", prev_text) and re.match(r"[가-힣]", text) else " "
                sec.paragraphs[-1] = (prev_text + sep + text, prev_page, prev_label)
            else:
                sec.paragraphs.append((text, page.number, page.page_label))
    return [s for s in sections if s.paragraphs]


def _split(paragraphs: list[tuple[str, int, str | None]]) -> list[list[tuple[str, int, str | None]]]:
    groups: list[list] = []
    cur: list = []
    size = 0
    for para in paragraphs:
        if cur and size + len(para[0]) > MAX_CHARS:
            groups.append(cur)
            tail = cur[-1]
            cur = [tail] if len(tail[0]) <= OVERLAP_MAX else []
            size = sum(len(p[0]) for p in cur)
        cur.append(para)
        size += len(para[0])
    if cur:
        groups.append(cur)
    return groups


def chunk_pages(
    pages: list[Page], doc_id: str, source_file: str, chapters: dict[int, str] | None = None, merge_wraps: bool = True,
    max_depth: int | None = None,
) -> list[Chunk]:
    chunks: list[Chunk] = []
    for sec in build_sections(pages, chapters, merge_wraps, max_depth):
        sec_no = ".".join(map(str, sec.number)) if sec.number != (0,) else None
        for i, group in enumerate(_split(sec.paragraphs)):
            text = "\n".join(p[0] for p in group)
            refs = list(dict.fromkeys(f"{k} {n}" for k, n in CAPTION_RE.findall(text)))
            chunks.append(
                Chunk(
                    chunk_id=f"{doc_id}:{sec_no or 'front'}:{i}",
                    doc_id=doc_id,
                    source_file=source_file,
                    page_start=group[0][1],
                    page_end=group[-1][1],
                    page_label=group[0][2],
                    section_no=sec_no,
                    section_title=sec.title or None,
                    section_path=sec.path,
                    org=sec.org,
                    text=text,
                    figure_refs=[r for r in refs if r.startswith("그림")],
                    table_refs=[r for r in refs if r.startswith("표")],
                )
            )
    return chunks


def chunk_markdown(path: Path, doc_id: str, source_file: str) -> list[Chunk]:
    """Markdown 매뉴얼. 이미지 줄은 본문에서 빼고 figure_refs에 Data/raw 기준 경로로 넣는다(캡션·범례 줄은 남김)."""
    pages, chapters = load_markdown(path)
    base = posixpath.dirname(source_file)
    # 매뉴얼 섹션(## N.N)의 현상·확인·조치·불가 시를 한 청크로 (manual_ref·평가 gold가 N.N 단위)
    chunks = chunk_pages(pages, doc_id, source_file, chapters, merge_wraps=False, max_depth=2)
    for c in chunks:
        c.figure_refs = [posixpath.normpath(posixpath.join(base, m)) for m in MD_IMAGE_RE.findall(c.text)]
        c.text = "\n".join(ln for ln in MD_IMAGE_RE.sub("", c.text).split("\n") if ln.strip())
    return [c for c in chunks if c.text]
