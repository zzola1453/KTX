"""위험성평가 코드별 삽화. 사람이 고른 그림만 쓴다 (app/briefing/illust/<코드>.jpg, git 추적 — 배포 서버에 그대로 간다).

후보는 이미지 전용 환경에서 scripts/make_illustrations.py가 Data/using/illust_candidates/<코드>/<n>.png로 만든다.
브리핑할 때 그림을 새로 생성하지 않는다 — 안전수칙에 어긋난 그림(안전대 없이 고소작업 등)이 걸러지지 않은 채 교육에 나갈 수 있어서.
"""

import json
import re
from functools import lru_cache
from pathlib import Path

from app.config import get_settings

CHOSEN_DIR = Path(__file__).with_name("illust")
CODE_RE = re.compile(r"^(?:건축|설비|공통|사무|승강|단계)-\d{1,2}$")  # 단계-N: 작업 단계 그림(step_illust.json)
STEPS_FILE = Path(__file__).with_name("step_illust.json")
JPG_SIZE = 768  # 카드에는 460px로 들어간다. 저장소 크기를 줄이려고 jpg로 줄여 둔다


def candidates_dir() -> Path:
    return get_settings().using_dir / "illust_candidates"


def image_for(code: str) -> str | None:
    p = CHOSEN_DIR / f"{code}.jpg"
    return str(p) if CODE_RE.match(code) and p.exists() else None


def candidate_path(code: str, n: int) -> Path | None:
    if not CODE_RE.match(code):
        return None
    p = candidates_dir() / code / f"{n}.png"
    return p if p.exists() else None


def listing() -> list[dict]:
    """코드별 후보 번호와 고른 그림 여부. 후보가 없는 코드도 고른 그림이 있으면 넣는다."""
    codes = {p.name for p in candidates_dir().glob("*") if p.is_dir() and CODE_RE.match(p.name)}
    codes |= {p.stem for p in CHOSEN_DIR.glob("*.jpg") if CODE_RE.match(p.stem)}

    def key(c: str):
        kind, n = c.split("-")
        return ("건축설비공통사무승강단계".find(kind), int(n))

    out = []
    for code in sorted(codes, key=key):
        nums = sorted(int(p.stem) for p in (candidates_dir() / code).glob("*.png") if p.stem.isdigit())
        out.append({"code": code, "candidates": nums, "chosen": image_for(code) is not None})
    return out


def choose(code: str, n: int) -> Path:
    from PIL import Image

    src = candidate_path(code, n)
    if src is None:
        raise FileNotFoundError(f"후보 없음: {code} #{n}")
    CHOSEN_DIR.mkdir(exist_ok=True)
    img = Image.open(src).convert("RGB")
    img.thumbnail((JPG_SIZE, JPG_SIZE))
    out = CHOSEN_DIR / f"{code}.jpg"
    img.save(out, quality=85)
    return out


def unchoose(code: str) -> None:
    if CODE_RE.match(code):
        (CHOSEN_DIR / f"{code}.jpg").unlink(missing_ok=True)


@lru_cache(maxsize=1)
def step_catalog() -> list[dict]:
    """작업 단계 그림 목록 [{id, label, specific, keywords, prompt}]."""
    return json.loads(STEPS_FILE.read_text(encoding="utf-8"))["items"]


def step_labels() -> dict[str, str]:
    return {x["id"]: x["label"] for x in step_catalog()}


def step_image(line: str) -> str | None:
    """계획서 작업 줄('천정보수작업: 재료준비 → 작업발판 설치 → …')에 맞는 고른 그림.
    작업명(':' 앞)에 맞는 작업 종류 그림을 먼저, 없으면 줄 전체에서 작업 종류 → 공통 단계 순으로 찾는다.
    고른 그림이 있는 항목만 본다(없으면 None — 카드는 글자만)."""
    head = line.split(":", 1)[0] if ":" in line else line
    items = [x for x in step_catalog() if image_for(x["id"])]
    for text, kinds in ((head, (True,)), (line, (True, False))):
        for specific in kinds:
            best = max(((sum(k in text for k in x["keywords"]), -i, x["id"]) for i, x in enumerate(items) if x["specific"] == specific),
                       default=(0, 0, None))
            if best[0]:
                return image_for(best[2])
    return None
