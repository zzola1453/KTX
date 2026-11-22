"""비슷한 작업 사고사례: 산업안전보건공단 '사망사고 고위험요인(SIF) 아카이브'에서 오늘 작업 코드에 맞는 실제 사고를 고른다.

우리 자료(위험정보 5번)에는 재해 건수만 있고 사고 경위가 없어, 교육 때 "실제로 이렇게 다쳤다"를 보여 줄 공공데이터를 붙인다.
자료는 scripts/fetch_sif_cases.py로 받아 둔 Data/public/sif_cases.jsonl (사내망에서 API를 부르지 않는다). 파일이 없으면 사례 없이 진행.

LLM을 쓰지 않는다 — 코드별 검색어(TERMS, 사람이 고른 말)로 기인물·작업 분류·사고 개요를 맞춘다.
엉뚱한 사례가 붙으면 오히려 역효과라 검색어가 없는 코드(이동·출퇴근·사무 등)는 사례를 붙이지 않고,
기인물·작업 분류와 사고 개요 둘 다에 검색어가 나와야 후보가 된다. 사례 원문은 요약하지 않는다.
"""

import json
import re
from functools import lru_cache

from app.config import get_settings
from app.schemas import AccidentCase, BriefingResult

SOURCE = "한국산업안전보건공단 사망사고 고위험요인(SIF) 아카이브"
MAX_CASES = 2
LONG = 160  # 개요가 이보다 길면 카드·낭독이 길어져 뒤로 민다

# 코드 → (검색어, 제외어). 검색어가 기인물(orgtNm)·고위험작업 상황(situation)·건설업 공종 분류 중 하나와 사고 개요에 함께 나와야 후보.
# 너무 흔한 말('바닥', '판넬', '천공')은 다른 작업 사고를 끌어와 구체적인 말만 쓴다.
TERMS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "건축-1": (("바닥재", "장판", "데코타일", "바닥 마감", "에폭시", "바닥 보수"), ()),
    "건축-2": (("미장",), ()),
    "건축-3": (("타일",), ()),
    "건축-4": (("목공", "목재", "둥근톱", "목재가공"), ()),
    "건축-5": (("분전반", "배전반", "전기판넬", "차단기", "제어반"), ()),
    "건축-6": (("경량", "칸막이"), ()),
    "건축-7": (("샌드위치", "판넬", "패널"), ("분전반", "배전반")),
    "건축-8": (("조적", "벽돌", "블록"), ()),
    "건축-9": (("도배",), ()),
    "건축-10": (("천장", "천정", "반자"), ("천장크레인", "천장주행")),
    "건축-11": (("창호", "창문", "유리"), ()),
    "건축-12": (("자동문",), ()),
    "건축-13": (("셔터",), ()),
    "건축-14": (("슬레이트", "채광창", "썬라이트", "선라이트", "강판지붕", "지붕"), ()),
    "건축-15": (("지붕", "옥상", "슬래브"), ("슬레이트", "채광창")),
    "건축-16": (("방수",), ()),
    "건축-17": (("코킹", "실리콘", "실란트"), ()),
    "건축-18": (("도장", "페인트"), ()),
    "건축-19": (("환풍기", "환기팬", "배기팬", "송풍기"), ()),
    "건축-20": (("홈통", "선홈통", "물받이"), ()),
    "설비-1": (("배관",), ()),
    "설비-2": (("배관", "오수"), ()),
    "설비-3": (("화장실", "변기", "위생도기", "세면기", "소변기"), ()),
    "설비-4": (("공조", "공기조화", "냉각탑"), ()),
    "설비-5": (("에어컨", "실외기", "냉방"), ()),
    "설비-6": (("보일러",), ()),
    "설비-7": (("저수조", "물탱크 내부", "수조 내부", "물탱크 청소", "수조 청소"), ("제조",)),
    "설비-8": (("온수기",), ()),
    "설비-9": (("펌프",), ("콘크리트펌프", "펌프카")),
    "설비-10": (("배관",), ()),
    "설비-11": (("정화조", "오수처리", "맨홀"), ()),
    "설비-12": (("분전반", "배전반", "제어반", "수배전반"), ("운반", "조립")),
    "설비-13": (("배풍기", "집진기", "환기설비", "국소배기"), ()),
    "설비-14": (("소화약제", "소화설비", "이산화탄소", "가스계"), ()),
    "설비-15": (("소방", "스프링클러", "소화전"), ()),
    "공통-5": (("사다리",), ()),
    "공통-6": (("이동식비계", "이동식 비계", "비계"), ("달비계",)),
    "공통-7": (("고소작업대", "리프트", "렌탈", "시저"), ()),
    "공통-9": (("용접", "용단"), ()),
    "공통-10": (("절단기", "그라인더", "커팅기", "원형톱", "고속절단"), ()),
    "공통-11": (("드릴",), ()),
    "공통-12": (("타카", "네일건"), ()),
    "공통-13": (("연삭",), ()),
    "공통-15": (("선로", "열차", "철도", "궤도"), ()),
    "공통-16": (("폭염", "열사병", "온열", "한파"), ()),
    "승강-1": (("승강기", "엘리베이터"), ()),
}


@lru_cache
def _load(path: str, mtime: float) -> tuple[dict, ...]:  # noqa: ARG001 — mtime은 캐시 무효화용
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return tuple(rows)


def load_cases() -> tuple[dict, ...]:
    p = get_settings().briefing_cases_path
    return _load(str(p), p.stat().st_mtime) if p.exists() else ()


def _strong(r: dict) -> str:
    """기인물·고위험작업 상황, 건설업이면 공종 분류도. 전업종의 분류는 업종(위생용종이제품제조업…)이라 넣지 않는다."""
    keys = ("orgtNm", "situation", *(("sifMclsfNm", "sifSclsfNm") if r.get("cateSeNm") == "건설업" else ()))
    return " ".join(str(r.get(k) or "") for k in keys)


def _weak(r: dict) -> str:
    return " ".join(str(r.get(k) or "") for k in ("disasterOverview", "disasterFactor"))


def _year(r: dict) -> int:
    m = re.search(r"(20\d\d)년", r.get("disasterOverview") or "")
    return int(m[1]) if m else 0


def measures(text: str) -> list[str]:
    return [re.sub(r"\s+", " ", x.strip(" ▶•-·\t")) for x in re.split(r"\n|▶", text or "") if x.strip(" ▶•-·\t")]


def repeats(factor: str, overview: str) -> bool:
    """재해유발요인이 개요를 거의 되풀이하면(어절 70% 이상 겹침) 카드에 따로 안 쓴다."""
    words = re.findall(r"[가-힣A-Za-z0-9]{2,}", factor)
    return bool(words) and sum(w in overview for w in words) / len(words) >= 0.7


def score(r: dict, terms: tuple[str, ...], exclude: tuple[str, ...]) -> float:
    strong, weak = _strong(r), _weak(r)
    if any(x in strong or x in weak for x in exclude):
        return 0
    s = sum(3 for t in terms if t in strong)
    w = sum(2 for t in terms if t in weak)
    if not s or not w:  # 기인물·분류에만 나오고 개요엔 없으면 다른 작업 중 사고(미장 공종인데 옹벽 자재 인양), 개요에만 나오면 우연 겹침
        return 0
    s += w + (1 if r.get("cateSeNm") == "건설업" else 0)  # 우리 일(건물 유지보수)은 건설업 사례가 더 가깝다
    if len(r.get("disasterOverview") or "") > LONG:
        s -= 2
    if not measures(r.get("dcrsCntrplnCn") or ""):
        s -= 3
    return s + _year(r) / 10000  # 같은 점수면 최근 사고


def to_case(r: dict, code: str) -> AccidentCase:
    cat = " > ".join(x for x in (r.get("sifLclsfNm"), r.get("sifMclsfNm"), r.get("sifSclsfNm")) if x)
    return AccidentCase(id=r.get("id", ""), code=code, overview=(r.get("disasterOverview") or "").strip(),
                        cause=r.get("orgtNm") or "", type=r.get("disasterType") or "",
                        factor=re.sub(r"[『』]", "", r.get("disasterFactor") or "").strip(),
                        measures=measures(r.get("dcrsCntrplnCn") or ""), category=cat, industry=r.get("cateSeNm") or "")


def best_case(code: str, rows=None, skip: set[str] | frozenset = frozenset()) -> AccidentCase | None:
    if code not in TERMS:
        return None
    terms, exclude = TERMS[code]
    rows = load_cases() if rows is None else rows
    scored = [(score(r, terms, exclude), r) for r in rows if r.get("id") not in skip]
    scored = [x for x in scored if x[0] > 0]
    if not scored:
        return None
    return to_case(max(scored, key=lambda x: x[0])[1], code)


def similar_cases(r: BriefingResult, rows=None, limit: int = MAX_CASES) -> list[AccidentCase]:
    """오늘 작업 코드에서 사례를 고른다. 주의작업(허가·재해 기록) → 체크포인트 코드 → 나머지 계획서 코드 순, 코드당 하나."""
    rows = load_cases() if rows is None else rows
    if not rows:
        return []
    order = [c.code for c in r.codes if c.permit or c.accidents]
    order += [c.code for c in r.checkpoints] + [c.code for c in r.codes if not c.suggested]
    out, used = [], set()
    for code in dict.fromkeys(order):
        if len(out) >= limit:
            break
        case = best_case(code, rows, used)
        if case:
            out.append(case)
            used.add(case.id)
    return out


def speak_overview(text: str) -> str:
    """낭독용: ○○/OO 현장 → 한 현장, 재해자·피재자 → 작업자."""
    text = re.sub(r"[○O0◯]{2,}\s*", "한 ", text)
    text = re.sub(r"(피재자|재해자|피해자)", "작업자", text)
    return text.strip().rstrip(".") + "."
