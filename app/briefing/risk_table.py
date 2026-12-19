"""위험성평가표(.hwpx)와 안전보건상 위험정보(.hwp)를 코드(건축-1, 공통-5 …)별로 읽는다.

작업계획서에는 위험성평가가 "공통-1,2,3 사무-1,3 건축-1,3"처럼 번호로만 적혀 있어
이 코드를 펼쳐 세부 유해위험요인과 안전조치를 교육 자료에 넣는 것이 브리핑의 핵심이다.

위험성평가표 양식(서식5): 코드마다 표 하나. 0행 (1열)="작업명 / 코드", 2행 (1열)=작업내용,
5행부터 (0열)="유해위험요인(재해형태)", (2열)=현재의 안전보건조치. 한 코드가 여러 쪽이면 표가 반복된다 → 항목을 합친다.
"""

import json
import os
import re
import threading
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
CODE_RE = re.compile(r"(건축|설비|공통|사무|승강)-(\d+)")
# "공통-1,2,3,4,5,8,10,11 사무-1,3" : 분류명 뒤에 번호 목록. OCR이 쉼표를 마침표·공백으로 읽는 일이 있어 넓게 받는다
CODE_GROUP_RE = re.compile(r"(건축|설비|공통|사무|승강)\s*[-‐–—~]\s*((?:\d+\s*[,.、·\s]\s*)*\d+)")
BULLETS = ("-", "·", "•", "○")
TRAIL_TYPE_RE = re.compile(r"\(([^()]+)\)\s*$")  # "… 손가락 부상(베임)" → 재해형태 "베임"


@dataclass
class RiskItem:
    hazard: str  # 유해·위험요인
    accident: str  # 재해형태 (베임, 떨어짐 …)
    measures: list[str]  # 현재의 안전보건조치


@dataclass
class RiskCard:
    code: str
    name: str  # 작업(공정)명
    content: str = ""  # 작업내용
    items: list[RiskItem] = field(default_factory=list)
    hazard_info: str = ""  # 안전보건상 위험정보(5번 자료) 해당 코드 원문


def parse_codes(text: str) -> list[str]:
    """'위험성 평가 : 공통-1,2,3 사무-1,3 건축-1,3' → ['공통-1', '공통-2', … '건축-3'] (순서 유지, 중복 제거)"""
    out: list[str] = []
    for m in CODE_GROUP_RE.finditer(text or ""):
        for n in re.findall(r"\d+", m[2]):
            code = f"{m[1]}-{int(n)}"
            if code not in out:
                out.append(code)
    return out


def _cell_text(cell) -> str:
    lines = []
    for p in cell.iter(f"{HP}p"):
        t = "".join(x.text or "" for x in p.iter(f"{HP}t")).strip()
        if t:
            lines.append(t)
    return "\n".join(lines)


def _measures(text: str) -> list[str]:
    """'- 안전보호구(베임방지장갑,
보안경) 착용
- 안전수칙준수' → 항목별로.
    칸 안에 '-' 항목이 하나라도 있으면 '-' 없는 줄은 앞 항목의 줄바꿈으로 보고 잇는다. '-'가 없으면 줄마다 한 항목."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    bullets = any(l.startswith(BULLETS) for l in lines)
    items: list[str] = []
    for line in lines:
        if line.startswith(BULLETS) or not bullets or not items:
            items.append(line.lstrip("-·•○ ").strip())
        else:
            items[-1] += ("" if items[-1].endswith("(") else " ") + line
    return [i for i in items if i]


def _parse_tables(xml: bytes) -> list[RiskCard]:
    cards = []
    for tbl in ET.fromstring(xml).iter(f"{HP}tbl"):
        cells = {}
        for tc in tbl.iter(f"{HP}tc"):
            a = tc.find(f"{HP}cellAddr")
            if a is not None:
                cells[(int(a.get("colAddr")), int(a.get("rowAddr")))] = _cell_text(tc)
        head = cells.get((1, 0), "")
        m = CODE_RE.search(head)
        if not m or "작업" not in cells.get((0, 0), ""):
            continue
        code = m[0]
        name = head.replace(code, "").strip(" /\n")
        card = RiskCard(code=code, name=name, content=cells.get((1, 2), "").replace("\n", " "))
        for (col, row), text in sorted(cells.items(), key=lambda kv: (kv[0][1], kv[0][0])):
            if col != 0 or row < 5 or not text.strip():
                continue
            hazard = " ".join(text.split())
            t = TRAIL_TYPE_RE.search(hazard)
            card.items.append(RiskItem(
                hazard=hazard[: t.start()].strip() if t else hazard,
                accident=t[1].strip() if t else "",
                measures=_measures(cells.get((2, row), "")),
            ))
        cards.append(card)
    return cards


def parse_risk_hwpx(path: Path) -> dict[str, RiskCard]:
    out: dict[str, RiskCard] = {}
    with zipfile.ZipFile(path) as z:
        sections = sorted(n for n in z.namelist() if re.fullmatch(r"Contents/section\d+\.xml", n))
        for n in sections:
            for card in _parse_tables(z.read(n)):
                if card.code in out:  # 여러 쪽에 걸친 코드
                    out[card.code].items.extend(card.items)
                else:
                    out[card.code] = card
    return out


def split_hazard_info(paragraphs: list[str]) -> dict[str, str]:
    """안전보건상 위험정보(.hwp) 문단 목록을 코드별 원문으로 나눈다. 코드마다 '작업(공정)명 / 코드번호 / 이름 / 코드'로 시작."""
    out: dict[str, list[str]] = {}
    cur = None
    for i, p in enumerate(paragraphs):
        if p.startswith("작업(공정)명") and i + 3 < len(paragraphs) and CODE_RE.fullmatch(paragraphs[i + 3].strip()):
            cur = paragraphs[i + 3].strip()
            out.setdefault(cur, [])
            continue
        if cur:
            out[cur].append(p)
    return {k: "\n".join(v) for k, v in out.items()}


def _cache_path(using_dir: Path) -> Path:
    return using_dir / "briefing" / "risk_table.json"


def load_risk_table(risk_path: Path, hazard_path: Path | None = None, using_dir: Path | None = None) -> dict[str, RiskCard]:
    """위험성평가표(+위험정보)를 읽어 코드→RiskCard. using_dir가 있으면 원본 수정 시각 기준으로 JSON 캐시."""
    srcs = [p for p in (risk_path, hazard_path) if p and p.exists()]
    stamp = [p.stat().st_mtime for p in srcs]
    cache = _cache_path(using_dir) if using_dir else None
    if cache and cache.exists():
        try:
            data = json.loads(cache.read_text(encoding="utf-8"))
            if data.get("stamp") == stamp:
                return {
                    c["code"]: RiskCard(**{**c, "items": [RiskItem(**i) for i in c["items"]]})
                    for c in data["cards"]
                }
        except (ValueError, KeyError, TypeError):
            pass
    cards = parse_risk_hwpx(risk_path)
    if hazard_path and hazard_path.exists():
        from app.briefing.hwp_text import hwp_paragraphs

        for code, text in split_hazard_info(hwp_paragraphs(hazard_path)).items():
            if code in cards:
                cards[code].hazard_info = text
    if cache:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(
            json.dumps({"stamp": stamp, "cards": [asdict(c) for c in cards.values()]}, ensure_ascii=False),
            encoding="utf-8",
        )
    return cards


_TABLE: dict[str, RiskCard] | None = None


def risk_table() -> dict[str, RiskCard]:
    """설정 경로의 위험성평가표 (한 번 읽어 두고, 화면에서 자료를 새로 올리면 다시 읽음). 파일이 없으면 빈 dict."""
    global _TABLE
    if _TABLE is None:
        from app.config import get_settings

        s = get_settings()
        risk = s.korail_dir / s.risk_table_name
        _TABLE = load_risk_table(risk, s.korail_dir / s.hazard_info_name, s.using_dir) if risk.exists() else {}
    return _TABLE


# ── 화면에서 올리는 원본 자료 ──
# 코레일 자료는 저장소·설치 묶음에 넣지 않는다(외부 반출 불가). 사업소 담당자가 안전교육 화면에서 서버에 직접 올린다.
# 확장자로 종류를 가린다: 위험성평가표는 .hwpx, 안전보건상 위험정보는 .hwp. 파일 이름은 설정 이름으로 바꿔 저장한다.
SOURCE_KINDS = {".hwpx": "risk", ".hwp": "hazard"}
SOURCE_LABELS = {"risk": "위험성평가표", "hazard": "안전보건상 위험정보"}
_source_lock = threading.Lock()


def source_paths() -> dict[str, Path]:
    from app.config import get_settings

    s = get_settings()
    return {"risk": s.korail_dir / s.risk_table_name, "hazard": s.korail_dir / s.hazard_info_name}


def reload_risk_table() -> None:
    global _TABLE
    _TABLE = None


def check_source(kind: str, path: Path) -> int:
    """올린 파일이 그 양식인지 읽어 보고 찾은 코드 수를 돌려준다. 다른 파일(4번 대상 리스트 등)이면 ValueError."""
    try:
        if kind == "risk":
            n = len(parse_risk_hwpx(path))
        else:
            from app.briefing.hwp_text import hwp_paragraphs

            n = len(split_hazard_info(hwp_paragraphs(path)))
    except Exception as e:  # noqa: BLE001 — 깨진 파일·다른 형식
        raise ValueError(f"{SOURCE_LABELS[kind]} 파일을 읽지 못했습니다: {e}") from e
    if n == 0:
        raise ValueError(f"{SOURCE_LABELS[kind]} 양식이 아닙니다(건축-1·공통-5 같은 코드를 찾지 못함). 올린 파일을 확인하세요.")
    return n


def save_source(kind: str, data: bytes) -> int:
    """양식을 확인한 뒤 원본 자리에 저장한다. 이전 파일은 '<이름>.bak'으로 하나 남긴다. 찾은 코드 수를 돌려준다."""
    dest = source_paths()[kind]
    with _source_lock:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".upload")
        tmp.write_bytes(data)
        try:
            n = check_source(kind, tmp)
        except ValueError:
            tmp.unlink(missing_ok=True)
            raise
        if dest.exists():
            os.replace(dest, dest.with_name(dest.name + ".bak"))
        os.replace(tmp, dest)
        reload_risk_table()  # JSON 캐시는 원본 수정 시각으로 맞춰 보므로 저절로 새로 만들어진다
    return n


def source_status() -> dict:
    """화면 표시용: 자료마다 있는지·언제 올렸는지, 읽힌 코드 수."""
    from datetime import datetime

    out: dict = {}
    for kind, path in source_paths().items():
        st = path.stat() if path.exists() else None
        out[kind] = {
            "label": SOURCE_LABELS[kind], "name": path.name, "present": st is not None,
            "size": st.st_size if st else 0,
            "modified": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="minutes") if st else "",
        }
    table = risk_table()
    out["codes"] = len(table)
    out["with_info"] = sum(1 for c in table.values() if c.hazard_info)
    out["ready"] = bool(table)
    return out
