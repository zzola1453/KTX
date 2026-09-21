"""머리글·꼬리글·제어문자 제거와 한글 줄바꿈 복원."""

import re
from collections import Counter

from app.ingest.loader import PAGE_LABEL_RE, Page

CTRL_RE = re.compile(r"[​-‏  ﻿\x00-\x08\x0b\x0c\x0e-\x1f]")
TOC_LEADER_RE = re.compile(r"[…·.]{5,}")
CHAPTER_TAB_RE = re.compile(r"^[가-힣]{0,12}\d{1,2}장$")
MARGIN_RATIO = 0.12  # 페이지 위/아래 12% 영역을 머리글·꼬리글 후보로 본다


def find_running_headers(pages: list[Page], min_ratio: float = 0.05) -> set[str]:
    """위/아래 여백에서 여러 페이지에 반복되는 짧은 문자열 = 머리글(예: '비상시 조치', '이례 상황')."""
    cnt: Counter[str] = Counter()
    for p in pages:
        for b in p.blocks:
            t = b.text.strip()
            if len(t) <= 30 and (b.y0 < p.height * MARGIN_RATIO or b.y0 > p.height * (1 - MARGIN_RATIO)):
                cnt[t] += 1
    threshold = max(3, int(len(pages) * min_ratio))
    return {t for t, n in cnt.items() if n >= threshold}


def join_lines(text: str) -> str:
    """PDF 줄바꿈 복원. 줄 끝이 공백이면 단어 경계, 아니면 단어 중간에서 끊긴 것으로 보고 붙인다."""
    lines = text.split("\n")
    out = ""
    for ln in lines:
        if not ln.strip():
            continue
        if not out:
            out = ln
        elif out.endswith((" ", "\t")):
            out = out.rstrip() + " " + ln.lstrip()
        else:
            out += ln.lstrip()
    return re.sub(r"[ \t]+", " ", out).strip()


def clean_block_text(text: str) -> str:
    return join_lines(CTRL_RE.sub("", text))


def is_noise(text: str, y0: float, page: Page, headers: set[str]) -> bool:
    t = text.strip()
    in_margin = y0 < page.height * MARGIN_RATIO or y0 > page.height * (1 - MARGIN_RATIO)
    if in_margin and (t in headers or PAGE_LABEL_RE.match(t)):
        return True
    if TOC_LEADER_RE.search(t):  # 목차 줄
        return True
    if CHAPTER_TAB_RE.match(re.sub(r"\s+", "", t)):  # 장 인덱스 탭 (예: '인적 오류 1장')
        return True
    return len(t.replace("-", "").replace("•", "").strip()) <= 1  # 장식 기호
