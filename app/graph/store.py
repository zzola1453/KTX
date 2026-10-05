"""개념 그래프. 노드는 청크와 개념, 엣지는 "청크 A가 이름만 부른 개념을 청크 B가 설명한다"(Link).

엣지는 두 단계로 만든다.
  1. 설명하는 쪽: LLM이 뽑은 defines 중 그 이름이 제목이나 항목 머리에 실제로 나오는 것만 남긴다(is_heading).
  2. 부르는 쪽: 다른 섹션 본문에 그 이름이 나오면 잇는다(띄어쓰기 무시). LLM을 쓰지 않는다.
이름 유사도(임베딩)로 잇는 방식은 "방호"가 들어간 개념끼리 전부 이어져 버렸다(157청크에서 엣지 242개, 대부분 무관).

저장 형식은 사람이 열어 검수할 수 있게 JSON 한 파일(Data/using/graph.json)로 둔다.
"""

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from app.schemas import Chunk

MIN_NAME = 4  # 띄어쓰기 뺀 글자 수. "방호", "정차"처럼 짧은 말은 어디에나 나와 엣지가 무의미해진다
# 이보다 많은 청크에 나오는 개념은 일반어로 보고 잇지 않는다 ("열차 방호"는 40개 넘는 청크에 나온다)
# ponytail: 157청크에서 정한 값. 문서가 커지면 비율로 바꿀 것
MAX_DF = 20
MAX_TARGETS = 3  # 한 개념을 설명하는 섹션이 여럿이면(개요·구성·취급) 이만큼만 잇고, 어느 것을 볼지는 질문 때 LLM이 고른다
MIN_TAIL = 6  # "장시간 정전 시 축전지 방전 방지 조치"에서 조건을 뗀 "축전지 방전 방지 조치"도 개념으로 본다. "기관사 조치"처럼 짧으면 버린다

ENUM_RE = re.compile(r"^\s*(?:\(\d+\)|\d+[).]|[①-⑳❶-❿•\-–])\s*")
# 이름 바로 뒤에 이 조사가 오면 설명이 아니라 지시·상황이다: "차상 PSD 조작반을 수동 위치로…", "출입문이 열리지 않을 경우"
NOT_HEADING_AFTER = ("을", "를", "에", "으로", "로", "와", "과", "의", "이", "가", "나")


def norm(name: str) -> str:
    """띄어쓰기·괄호 표기 차이를 없앤다: '열차 방호 장치' = '열차방호장치', '승강장 안전문(PSD)' = '승강장안전문'."""
    return re.sub(r"\(.*?\)|[\s·‘’'\"“”]", "", name).lower()


def is_heading(concept: str, chunk: Chunk) -> bool:
    """개념 이름이 섹션 제목에 있거나, 본문 줄의 머리(항목 번호 바로 뒤)에 제목처럼 나오는지."""
    key = norm(concept)
    if key in norm(chunk.section_title or ""):
        return True
    for line in chunk.text.split("\n"):
        head = norm(ENUM_RE.sub("", ENUM_RE.sub("", line)))  # "(2) 1) …"처럼 번호가 겹친 줄
        if head.startswith(key) and not head[len(key):].startswith(NOT_HEADING_AFTER):
            return True
    return False


@dataclass
class Link:
    src: str  # 개념을 이름만 부른 청크
    dst: str  # 그 개념을 설명하는 청크
    concept: str


def org_compatible(a: str, b: str) -> bool:
    # 서울교통공사 섹션의 '제2종 방호'를 한국철도공사 섹션 설명으로 잇지 않는다
    return a == b or "공통" in (a, b)


def build_links(chunks: list[Chunk], extracted: dict[str, dict]) -> tuple[list[Link], dict[str, list[str]]]:
    """extracted: chunk_id → {"defines": [...]}.  (엣지, chunk_id → 검증을 통과한 defines) 반환"""
    text = {c.chunk_id: norm(c.text) for c in chunks}
    listed: dict[str, list[str]] = {}  # LLM이 뽑았고 제목·항목 머리에 실제로 나오는 개념
    for c in chunks:
        kept = []
        for n in extracted.get(c.chunk_id, {}).get("defines", []):
            if len(norm(n)) < MIN_NAME or not is_heading(n, c):
                continue
            kept.append(n)
            tail = n.rsplit(" 시 ", 1)[-1]
            if tail != n and len(norm(tail)) >= MIN_TAIL:
                kept.append(tail)
        if kept:
            listed[c.chunk_id] = list(dict.fromkeys(kept))

    names = {norm(n): n for ns in listed.values() for n in ns}
    df = {key: sum(key in t for t in text.values()) for key in names}
    # 개념 이름이 제목에 들어 있는 섹션도 그 개념을 설명한다 ("열차 방호 장치" → "열차 방호 장치의 기능 및 취급")
    defines = {c.chunk_id: list(listed.get(c.chunk_id, [])) for c in chunks}
    for c in chunks:
        title = norm(c.section_title or "")
        have = {norm(n) for n in defines[c.chunk_id]}
        defines[c.chunk_id] += [n for key, n in names.items() if key in title and key not in have]
    defines = {cid: ns for cid, ns in defines.items() if ns}

    by_id = {c.chunk_id: c for c in chunks}
    links = []
    for src in chunks:
        own = {norm(n) for n in defines.get(src.chunk_id, [])}
        targets: dict[str, list[Link]] = {}
        for dst_id, dst_names in defines.items():
            dst = by_id[dst_id]
            if dst.section_no == src.section_no or not org_compatible(src.org, dst.org):
                continue
            for name in dst_names:
                key = norm(name)
                if key in text[src.chunk_id] and key not in own and df[key] <= MAX_DF:
                    targets.setdefault(key, []).append(Link(src.chunk_id, dst_id, name))
        for cands in targets.values():
            # 같은 기관 섹션의 설명을 먼저, 그다음 문서 순서
            cands.sort(key=lambda ln: by_id[ln.dst].org != src.org)
            links.extend(cands[:MAX_TARGETS])
    return links, defines


class ConceptGraph:
    def __init__(self, links: list[Link], defines: dict[str, list[str]] | None = None):
        self.links = links
        self.defines = defines or {}
        self._out: dict[str, list[Link]] = {}
        for ln in links:
            self._out.setdefault(ln.src, []).append(ln)

    def out_links(self, chunk_id: str) -> list[Link]:
        return self._out.get(chunk_id, [])

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {"links": [asdict(ln) for ln in self.links], "defines": self.defines}
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "ConceptGraph":
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls([Link(**ln) for ln in data["links"]], data.get("defines"))
