"""작업계획서 검토 → 안전교육 브리핑 내용.

결정적으로 처리하는 것: 위험성평가 코드 펼치기, 없는 코드 표시, 보호구·공구·MSDS·작업수칙 추출.
LLM이 하는 것: 작업순서·안전조치 검토 의견, 빠진 위험성평가 코드 권고, 핵심 체크포인트, 낭독 대본.
LLM 출력은 근거 코드가 위험성평가표에 있는 것만 남긴다(지어낸 코드·근거 없는 체크포인트 제거).
LLM이 실패하면 코드별 첫 위험요인으로 체크포인트를 만들어 자료는 항상 나온다(fail-open).
"""

import json
import logging
import re
import uuid

from app.briefing.cases import similar_cases
from app.briefing.risk_table import RiskCard
from app.schemas import BriefingResult, Checkpoint, CodeCard, WorkPlan

log = logging.getLogger(__name__)

MAX_CHECKPOINTS = 6
MAX_SUGGEST = 3
MAX_PER_CODE = 2
GENERIC_PREFIX = ("공통-", "사무-")  # 이동·출퇴근·정리정돈·사무: 매일 붙는 코드라 체크포인트에서 뒤로
# 공통 코드 중 실제 작업 위험(고소·용접·공구·야간·선로·폭염): 보호구·공구 추출에 넣는다
WORK_COMMON = {f"공통-{n}" for n in range(5, 17)} - {"공통-8"}

# 보호구: (정규식, 표기). 위험성평가표·위험정보·계획서 문장에서 찾는다
PPE_RULES: list[tuple[str, str]] = [
    (r"안전모", "안전모"),
    (r"안전화", "안전화"),
    (r"안전대|안전그네|안전벨트", "안전대(안전그네)"),
    (r"보안경", "보안경"),
    (r"보안면|용접면", "보안면"),
    (r"송기\s*마스크|공기호흡기", "송기마스크"),
    (r"방진\s*마스크|(?<!송기)(?<!방독)마스크", "방진마스크"),
    (r"방독\s*마스크", "방독마스크"),
    (r"귀마개|귀덮개", "귀마개"),
    (r"베임\s*방지\s*장갑|절단\s*방지\s*장갑", "베임방지장갑"),
    (r"절연\s*(?:장갑|보호구|화)", "절연보호구"),
    (r"(?<!베임방지)(?<!절연)(?<!방지)장갑", "안전장갑"),
    (r"방호복|보호복", "보호복"),
]
TOOL_RE = re.compile(r"공구|드릴|그라인더|절단기|연삭기|타카|사다리|비계|리프트|측정기|검전기|검정기|롤러|컷터|커터|용접기|펌프|호이스트")
SECTION_RE = re.compile(r"^○")


def ppe_from(texts: list[str]) -> list[str]:
    joined = "\n".join(texts)
    return [name for rx, name in PPE_RULES if re.search(rx, joined)]


def _section_lines(info: str, head: str) -> list[str]:
    """위험정보 원문에서 '○ <head>…' 아래 '- …' 줄들."""
    out, on = [], False
    for line in info.splitlines():
        s = line.strip()
        if SECTION_RE.match(s):
            on = head in s
            continue
        if on and s.startswith("-") and len(s) > 1:
            out.append(s.lstrip("- ").strip())
    return out


def process_steps(info: str) -> list[str]:
    """위험정보의 '공정(작업)순서' 흐름도 → 표준 작업순서. 표가 줄글로 풀려 순서·장비·수량 칸이 섞여 있어서,
    '↓' 바로 앞뒤 줄을 단계로 보고 장비 줄(뒤에 수량 숫자가 오거나 장비 이름)과 '○' 항목은 뺀다.
    한 단계가 두 줄로 끊긴 것('… 작성' / '및 … 협의', '… 보고 및' / '사용자 …')은 잇는다."""
    raw = [s.strip() for s in info.splitlines() if s.strip()]
    lines: list[str] = []
    for s in raw:
        if lines and lines[-1] != "↓" and s != "↓" and (s.startswith("및 ") or lines[-1].endswith((" 및", ","))):
            lines[-1] = f"{lines[-1]} {s}"
        else:
            lines.append(s)
    tools = set(tools_from(info))
    is_num = lambda s: re.fullmatch(r"[\d.]+", s) is not None  # noqa: E731
    out: list[str] = []
    for i, s in enumerate(lines):
        if s == "↓" or s.startswith(("○", "안전모,")) or is_num(s) or s in tools or s in out:  # '안전모, 안전화…'는 장비 칸
            continue
        near_arrow = (i > 0 and lines[i - 1] == "↓") or (i + 1 < len(lines) and lines[i + 1] == "↓")
        qty_next = i + 1 < len(lines) and is_num(lines[i + 1])
        if near_arrow and not qty_next and (" " in s or len(s) > 6):  # 공백 없는 짧은 말('사다리')은 장비 칸
            out.append(s)
    return out


def chemical_lines(info: str) -> list[str]:
    """'○ 기계･기구 및 설비의 사양서, 물질안전보건자료 등…' 아래 줄 중 화학제품만. 원본 칸에 장비 사양
    ('디월트 충전햄머드릴(DCH333)'), '공구 매뉴얼', 칸 이름('물질안전보건자료')이 섞여 있어 뺀다."""
    return [x for x in _section_lines(info, "물질안전보건자료")
            if not TOOL_RE.search(x) and "매뉴얼" not in x and x.strip(" ,") != "물질안전보건자료"]


def permit_needed(info: str) -> bool:
    """'○ 안전작업허가증 필요작업 유무(유■, 무□)' → True."""
    return re.search(r"안전작업허가증\s*필요작업\s*유무\s*\(\s*유\s*■", info) is not None


def accident_record(info: str) -> str:
    """'○ 재해사례, 재해통계…' 아래 건수 ('아차사고 2건, 산업재해 1건'). 원본에 건수만 있고 경위는 없다."""
    lines = [x for x in _section_lines(info, "재해사례") if re.search(r"\d+\s*건", x)]
    return ", ".join(re.sub(r"([가-힣])(\d)", r"\1 \2", x) for x in lines)


TOOL_SKIP_RE = re.compile(r"확인|설치|후|작업|정리|청소|운반|배치|점검|사용|준비|측정기:|음주|컴퓨터|프린터|서류|^[가-힣]+-[가-힣]")  # 마지막: '공기구-드릴' 같은 코드명
TOOL_MAX = 12


def tools_from(info: str) -> list[str]:
    """위험정보의 '기계･기구 및 설비' 칸에서 장비 이름 줄만: '수공구(스크래퍼, 헤라,망치,정)', '* 그라인더: Dewalt(DCG-405)'.
    공정 순서 문장('사다리 상태 확인 …')·코드명('공기구-드릴')은 뺀다."""
    out = []
    for line in info.splitlines():
        s = line.strip().lstrip("* ").strip()
        if s and len(s) <= 40 and TOOL_RE.search(s) and not TOOL_SKIP_RE.search(s.split(":")[0])                 and not s.startswith(("○", "-", "(")):
            out.append(s)
    return out


def code_card(card: RiskCard, suggested: bool = False) -> CodeCard:
    return CodeCard(
        code=card.code, name=card.name, content=card.content,
        items=[{"hazard": i.hazard, "accident": i.accident, "measures": i.measures} for i in card.items],
        chemicals=chemical_lines(card.hazard_info),
        rules=_section_lines(card.hazard_info, "작업표준"),
        steps=process_steps(card.hazard_info), permit=permit_needed(card.hazard_info),
        accidents=accident_record(card.hazard_info), suggested=suggested,
    )


def _uniq(xs):
    seen, out = set(), []
    for x in xs:
        if x and x not in seen:
            seen.add(x)
            out.append(x)
    return out


# ── LLM 1: 검토 ──
REVIEW_PROMPT = """당신은 코레일 건축사업소의 안전관리 담당자입니다. 오늘 작업계획서와 위험성평가표(코드별 유해위험요인·안전조치)를 검토해 아침 안전교육 내용을 만듭니다.

규칙:
1. step_review: 계획서의 작업순서·작업방법을 위험성평가 자료의 '표준 공정순서'(계획서 코드와 '작업명과 관련된 코드'에 있는 것만)와 대조해, 빠졌거나 순서가 맞지 않는 단계를 짧게 적습니다(최대 4개).
   각 의견 끝에 근거 코드를 괄호로 붙입니다 (예: "전원 차단 확인 단계가 없음 (설비-11 표준 공정순서)"). 표준 공정순서에 없는 일반론은 쓰지 않습니다. 문제가 없으면 빈 목록.
2. safety_review: 작업 내용에 있는 위험(예: 밀폐공간, 전기, 사다리, 화학물질, 중량물)에 비해 계획서의 안전조치가 부족한 점을 적습니다(최대 4개).
   계획서의 '위험성평가 코드'에 이미 있는 코드를 빠졌다고 쓰지 않습니다. 빠진 코드는 suggest_codes에만 넣습니다.
3. suggest_codes: 작업 내용상 필요한데 계획서에 없는 위험성평가 코드. 반드시 '전체 코드 목록'에 있는 코드만, 최대 3개. 없으면 빈 목록.
4. checkpoints: 구두 교육에서 놓치기 쉬운 핵심 주의사항 최대 6개. 오늘 작업에 직접 해당하는 코드(건축·설비·승강, 사다리·전동공구 등)를 먼저, 이동·출퇴근·사무 같은 공통 코드는 뒤로 둡니다.
   - title: 현장에서 바로 알아듣는 한 줄 (예: "사다리는 2인 1조, 최상단 작업 금지")
   - detail: 위험요인과 안전조치를 위험성평가표 문장에 근거해 1~2문장
   - code: 근거가 된 코드 (계획서 코드 또는 suggest_codes 중 하나)
   - task: 해당 작업명
5. 위험성평가표에 없는 내용을 지어내지 않습니다. 한국어로만 씁니다.
JSON으로만 답합니다."""


def review_schema(codes: list[str]) -> dict:
    code = {"type": "string", "enum": codes} if codes else {"type": "string"}
    return {
        "type": "object",
        "properties": {
            "step_review": {"type": "array", "items": {"type": "string"}},
            "safety_review": {"type": "array", "items": {"type": "string"}},
            "suggest_codes": {"type": "array", "items": code},
            "checkpoints": {"type": "array", "items": {
                "type": "object",
                "properties": {"title": {"type": "string"}, "detail": {"type": "string"}, "code": code,
                               "task": {"type": "string"}},
                "required": ["title", "detail", "code"],
            }},
        },
        "required": ["step_review", "safety_review", "suggest_codes", "checkpoints"],
    }


def plan_text(plan: WorkPlan) -> str:
    lines = [f"작업장소: {plan.site}", "작업명:"] + [f"- {t}" for t in plan.tasks]
    lines += ["작업순서:"] + [f"- {s}" for s in plan.steps]
    lines += ["작업방법:"] + [f"- {m}" for m in plan.methods]
    lines += ["계획서의 위험요인·안전조치:"] + [f"- [{h.phase}] {h.hazard} → {h.measure}" for h in plan.hazards]
    lines.append(f"위험성평가 코드: {', '.join(plan.risk_codes) or '(없음)'}")
    return "\n".join(lines)


def cards_text(cards: list[CodeCard]) -> str:
    out = []
    for c in cards:
        out.append(f"[{c.code}] {c.name} ({c.content})")
        out += [f"  - {i['hazard']}({i['accident']}): {'; '.join(i['measures'])}" for i in c.items]
        if c.steps:
            out.append(f"  표준 공정순서: {' → '.join(c.steps)}")
        if c.permit:
            out.append("  안전작업허가증 필요 작업")
        if c.accidents:
            out.append(f"  재해 기록: {c.accidents}")
    return "\n".join(out)


def _llm_json(llm, system: str, user: str, schema: dict) -> dict:
    try:
        data = json.loads(llm.chat([{"role": "system", "content": system}, {"role": "user", "content": user}], format=schema))
        return data if isinstance(data, dict) else {}
    except Exception as e:  # noqa: BLE001 — fail-open
        log.warning("브리핑 LLM 실패: %s", e)
        return {}


# ── 근거 코드 바로잡기 ──
# 모델이 내용은 맞게 쓰고 근거 코드만 엉뚱하게 붙이는 일이 있다(사다리 주의사항에 설비-3 위생설비).
# 가장 믿을 만한 신호는 코드 이름(작업명)의 말이 체크포인트에 나오는가다('고소장비-사다리작업'의 '사다리').
# 본문 단어 겹침만으로 고르면 짧은 문장끼리 우연히 겹친 말(바닥·주변·금지) 때문에 엉뚱한 코드로 바뀌어서,
# 모델이 고른 코드가 문장과 전혀 안 맞고 다른 코드 이름이 제목에 나올 때만 바꾼다. 여럿이면 본문 겹침으로 고른다.
_STOP_NOUNS = {"작업", "안전", "착용", "철저", "확인", "주의", "실시", "사용", "시행", "작업자", "작업장", "설비", "장비", "기구", "기계"}


def _nouns(text: str) -> set[str]:
    from app.retrieval.bm25 import _kiwi

    return {t.form for t in _kiwi().tokenize(text) if t.tag in ("NNG", "NNP", "XR") and len(t.form) > 1} - _STOP_NOUNS


def _name_words(c: CodeCard) -> set[str]:
    """작업명·작업내용의 단어 ('공기구-드릴' → 공기구, 드릴 / '고속절단기(그라인더, 타일커팅기 …)').
    형태소 분석을 거치지 않는다 — '드릴'을 '드리다'로 읽어 버린다."""
    return set(re.findall(r"[가-힣]{2,}", f"{c.name} {c.content}")) - _STOP_NOUNS


def _matches(words: set[str], text: str, nouns: set[str]) -> list[str]:
    """이름 단어가 문장에 있거나('드릴'), 문장의 명사가 이름 단어 안에 있으면('타일' ⊂ '타일커팅기') 일치."""
    return sorted(w for w in words if w in text or any(n in w for n in nouns))


def _card_text(c: CodeCard) -> str:
    return " ".join([c.name, c.content] + [f"{i['hazard']} {' '.join(i['measures'])}" for i in c.items])


def reattribute(checkpoints: list[Checkpoint], cards: list[CodeCard]) -> list[Checkpoint]:
    """체크포인트마다 근거 코드를 확인하고, 이름이 맞는 코드가 따로 있으면 바꾼다. 바꾼 경우 로그를 남긴다."""
    if len(cards) < 2:
        return checkpoints
    names = {c.code: _name_words(c) for c in cards}
    body = {c.code: _nouns(_card_text(c)) for c in cards}
    df: dict[str, int] = {}  # 여러 코드에 두루 나오는 명사(넘어짐·보호구)는 덜 친다
    for g in body.values():
        for w in g:
            df[w] = df.get(w, 0) + 1

    for cp in checkpoints:
        text, title = f"{cp.title} {cp.detail}", _nouns(cp.title)
        # 그대로 두는 경우: 모델이 고른 코드의 이름이 문장에 나오거나, 그 코드 본문에 제목의 특징적인 말(두 코드 이하에만 나옴)이 있다
        if cp.code not in body or _matches(names[cp.code], text, _nouns(text)) or any(df[w] <= 2 for w in title & body[cp.code]):
            continue
        # 바꾸는 근거는 제목에서만 찾는다 (설명 문장에 곁들인 '바닥'·'타일'·'이동'이 다른 코드 이름과 우연히 겹쳐서)
        # 이동·출퇴근·사무처럼 매일 붙는 코드로는 바꾸지 않는다 — 고치려는 건 작업 위험의 출처다
        hits = {code: _matches(ws, cp.title, title) for code, ws in names.items()
                if not (code.startswith(GENERIC_PREFIX) and code not in WORK_COMMON)}
        candidates = [code for code, hit in hits.items() if hit]
        if not candidates:
            continue
        best = max(candidates, key=lambda code: (len(hits[code]), sum(1 / df[w] for w in title & body[code])))
        log.info("체크포인트 근거 코드 %s → %s (이름 일치 %s): %s", cp.code, best, hits[best], cp.title)
        cp.code = best
    return checkpoints


def fallback_checkpoints(cards: list[CodeCard]) -> list[Checkpoint]:
    ordered = sorted(cards, key=lambda c: c.code.startswith(GENERIC_PREFIX))
    out = []
    for c in ordered:
        if c.items:
            i = c.items[0]
            out.append(Checkpoint(title=f"{c.name}: {i['hazard']}", detail="; ".join(i["measures"]), code=c.code))
    return out[:MAX_CHECKPOINTS]


# ── LLM 2: 낭독 대본 ──
SCRIPT_PROMPT = """아침 안전교육에서 관리감독자가 그대로 읽을 대본을 씁니다. 계획서 내용을 먼저 설명하고 안전교육으로 이어갑니다.
- opening: 인사와 오늘 작업 일시·장소·작업 내용 소개 2~3문장
- plan_steps: 계획서 작업순서의 줄마다 한 단락(1~2문장)씩, 주어진 줄 수와 순서 그대로. 그 줄의 작업을 순서대로 짚고,
  위험한 단계에서는 무엇을 조심할지 한마디 붙입니다. 그 줄에 없는 단계는 더하지 않습니다. 작업순서가 없으면 빈 목록.
- points: 체크포인트마다 한 단락(2~3문장)씩, 주어진 순서 그대로. 위험요인 → 지킬 행동 순서로, 말하듯 쉬운 문장
- closing: 전달사항이 있으면 먼저 전하고, 보호구 착용 확인과 마무리 1~2문장 ("안전하지 않으면 작업하지 않는다" 구호 포함)
숫자·기호·괄호·영문 약어를 피하고 귀로 들어서 알 수 있게 씁니다. 주어진 내용에 없는 것은 더하지 않습니다. 한국어로만 씁니다.
JSON으로만 답합니다."""

SCRIPT_SCHEMA = {
    "type": "object",
    "properties": {"opening": {"type": "string"}, "plan_steps": {"type": "array", "items": {"type": "string"}},
                   "points": {"type": "array", "items": {"type": "string"}}, "closing": {"type": "string"}},
    "required": ["opening", "plan_steps", "points", "closing"],
}


def display_steps(steps: list[str]) -> list[str]:
    """계획서 작업순서를 카드·대본용 줄로: OCR이 '□ 작업순서 -바닥보수: 재료준비→…'처럼 칸 이름·글머리를 붙여 오고,
    작업방법 칸까지 이어 붙이는 일이 있어 '작업방법'이 나오면 거기서 끊는다. 화살표(→ ⇒ ->)는 ' → '로 맞춘다."""
    out = []
    for s in steps:
        s = re.sub(r"^[□■○●\-·•\s]*(?:작업\s*순서)?[\s:\-·]*", "", s.strip())
        if re.match(r"작업\s*방법", s):
            break
        s = re.sub(r"\s*(?:→|⇒|->|=>)\s*", " → ", s)
        if s:
            out.append(s)
    return out


def split_step(line: str) -> tuple[str, list[str]]:
    """'천정보수작업: 재료준비 → 작업발판 설치 → …' → ('천정보수작업', ['재료준비', '작업발판 설치', …]). 작업명이 없으면 ('', [줄])."""
    head, flow = (line.split(":", 1) if ":" in line and line.index(":") <= 20 else ("", line))
    parts = [x.strip(" ,") for x in flow.split(" → ") if x.strip(" ,")]
    return head.strip(), parts


def step_fallback(line: str) -> str:
    head, parts = split_step(line)
    flow = ", ".join(parts)
    return f"{head}{topic(head)} {flow} 순서로 진행합니다." if head and len(parts) > 1 else f"{line.replace(' → ', ', ')}."


def topic(word: str) -> str:
    """받침 있으면 '은', 없으면 '는' ('마감재 보수는', '바닥보수작업은'). 끝 괄호는 낭독에서 빠지므로 그 앞 글자로 본다('이동(도보)'→'은')."""
    ch = re.sub(r"\s*\([^)]*\)\s*$", "", word).strip()[-1:] or "가"
    return "은" if "가" <= ch <= "힣" and (ord(ch) - 0xAC00) % 28 else "는"


def script_segments(llm, plan: WorkPlan, checkpoints: list[Checkpoint], ppe: list[str]) -> tuple[list[str], list[str]]:
    """([인사, 체크포인트별 단락…, 마무리], [작업순서 줄별 설명…]). 영상 카드와 맞춘다. 개수가 안 맞으면 기본 문장으로 채운다."""
    user = (
        f"작업일시: {plan.date}\n작업장소: {plan.site}\n작업: {', '.join(plan.tasks)}\n"
        + "작업순서(줄마다 plan_steps 하나):\n" + "".join(f"{n}. {x}\n" for n, x in enumerate(display_steps(plan.steps), 1))
        + f"확인 및 전달사항: {plan.notes or '(없음)'}\n필수 보호구: {', '.join(ppe)}\n체크포인트:\n"
        + "\n".join(f"{n}. {c.title} — {c.detail}" for n, c in enumerate(checkpoints, 1))
    )
    lines = display_steps(plan.steps)

    def fits(d: dict) -> bool:  # 카드와 1:1이어야 쓴다. 모델이 줄 수를 가끔 틀려서(실제로 작업 다섯 줄 전부 기본 문장이 됨) 한 번 더 묻는다
        return len(d.get("points") or []) == len(checkpoints) and len(d.get("plan_steps") or []) == len(lines)

    data = _llm_json(llm, SCRIPT_PROMPT, user, SCRIPT_SCHEMA)
    if data and not fits(data):
        log.info("대본 단락 수가 카드와 달라 다시 요청합니다")
        retry = _llm_json(llm, SCRIPT_PROMPT, user, SCRIPT_SCHEMA)
        data = retry if fits(retry) else data
    points = [str(p).strip() for p in data.get("points") or []]
    if len(points) != len(checkpoints) or not all(points):
        points = [f"{n}번째, {c.title}. {c.detail}" for n, c in enumerate(checkpoints, 1)]
    opening = str(data.get("opening") or "").strip() or (
        f"안녕하십니까. 오늘 작업은 {plan.site or '현장'}에서 {', '.join(plan.tasks[:3]) or '보수 작업'}입니다. "
        "작업 전에 꼭 지킬 안전수칙을 확인하겠습니다."
    )
    steps = [str(x).strip() for x in data.get("plan_steps") or []]
    if len(steps) != len(lines) or not all(steps):
        steps = [step_fallback(x) for x in lines]
    closing = str(data.get("closing") or "").strip() or (
        (f"전달사항입니다. {plan.notes}. " if plan.notes else "")
        + f"작업 전 {', '.join(ppe) or '안전보호구'} 착용을 서로 확인해 주십시오. 안전하지 않으면 작업하지 않는다. 오늘도 안전하게 작업합시다."
    )
    return [opening, *points, closing], steps


# '코드가 누락'류만 본다 — '공통-5 작업에 전도방지대 설치가 없음'처럼 코드는 있고 조치가 빠졌다는 의견은 살린다
MISSING_RE = re.compile(r"(?:코드|위험성\s*평가)[^.,]{0,25}(?:누락|빠[져졌짐]|없[음다]|미기재|미반영)")


def _opinions(items, plan_codes: list[str]) -> list[str]:
    """검토 의견 정리: 계획서에 이미 있는 코드를 '누락'이라고 한 의견은 버린다(실제로 공통-5가 있는데 누락이라고 쓴 예)."""
    out = []
    for x in items or []:
        x = str(x).strip()
        codes = set(re.findall(r"(?:건축|설비|공통|사무|승강)-\d+", x))
        if x and not (codes and codes <= set(plan_codes) and MISSING_RE.search(x)):
            out.append(x)
        elif x:
            log.info("계획서에 있는 코드를 누락이라 한 검토 의견 버림: %s", x)
    return out[:4]


def _grounded(items: list[str], plan_codes: list[str]) -> list[str]:
    """작업순서 의견은 모델에 넘긴 표준 공정순서(계획서 코드)를 근거로 댄 것만 남긴다.
    실제로 넘기지도 않은 설비-11·건축-16의 '표준 공정순서'를 인용한 의견이 나왔다."""
    out = []
    for x in items:
        codes = set(re.findall(r"(?:건축|설비|공통|사무|승강)-\d+", x))
        if codes and codes <= set(plan_codes):
            out.append(x)
        else:
            log.info("근거 코드가 없거나 계획서 밖인 작업순서 의견 버림: %s", x)
    return out


RELATED_STOP = {"작업", "설비", "공사", "보수", "점검", "관리", "업무"}
MAX_RELATED = 4


def related_codes(plan: WorkPlan, table: dict[str, RiskCard], known: list[str]) -> list[str]:
    """계획서 작업명·순서·방법에 이름이 나오는 작업 코드(공통·사무 제외, 계획서 코드 제외).
    계획서에 공통 코드만 적힌 경우가 많아(실제 바닥 보수 계획서에 공통-1~5만) 표준 공정순서를 대조할 근거를 넓힌다.
    '바닥작업' → '바닥'처럼 끝의 '작업'을 떼고 찾는다."""
    text = " ".join([*plan.tasks, *plan.steps, *plan.methods])
    hits = []
    for code, c in table.items():
        if code in known or code.startswith(GENERIC_PREFIX):
            continue
        words = {re.sub(r"작업$", "", w) for w in re.findall(r"[가-힣]{2,}", f"{c.name} {c.content}")}
        n = sum(1 for w in words - RELATED_STOP if len(w) >= 2 and w in text)
        if n:
            hits.append((n, code))
    return [code for _, code in sorted(hits, key=lambda x: -x[0])[:MAX_RELATED]]


def build_briefing(llm, plan: WorkPlan, table: dict[str, RiskCard]) -> BriefingResult:
    plan.risk_codes = _uniq(plan.risk_codes)
    known = [c for c in plan.risk_codes if c in table]
    unknown = [c for c in plan.risk_codes if c not in table]
    cards = [code_card(table[c]) for c in known]

    catalog = "\n".join(f"{c.code} {c.name}" for c in table.values())
    related = related_codes(plan, table, known)
    rel_text = cards_text([code_card(table[c]) for c in related]) if related else "(없음)"
    user = (f"## 작업계획서\n{plan_text(plan)}\n\n## 계획서 코드의 위험성평가표\n{cards_text(cards)}\n\n"
            f"## 작업명과 관련된 코드 (계획서에는 없음, 작업순서 대조·코드 권고 참고용)\n{rel_text}\n\n## 전체 코드 목록\n{catalog}")
    data = _llm_json(llm, REVIEW_PROMPT, user, review_schema(sorted(table)))

    suggested = [c for c in _uniq(data.get("suggest_codes") or []) if c in table and c not in known][:MAX_SUGGEST]
    cards += [code_card(table[c], suggested=True) for c in suggested]
    allowed = set(known) | set(suggested)
    checkpoints = []
    for cp in data.get("checkpoints") or []:
        try:
            c = Checkpoint(**{k: str(cp.get(k) or "").strip() for k in ("title", "detail", "code", "task")})
        except Exception:  # noqa: BLE001
            continue
        if c.code in allowed and c.title and c.detail:
            checkpoints.append(c)
    reattribute(checkpoints, [c for c in cards if c.code in allowed])
    # 오늘 작업 코드(건축·설비·고소·공구…)를 앞으로, 이동·출퇴근·사무는 뒤로 (모델마다 순서가 달라 코드로 정렬)
    checkpoints.sort(key=lambda c: c.code.startswith(GENERIC_PREFIX) and c.code not in WORK_COMMON)
    kept, per_code = [], {}  # 한 코드가 체크포인트를 독차지하지 않게(실제로 공통-1 이동이 셋)
    for c in checkpoints:
        per_code[c.code] = per_code.get(c.code, 0) + 1
        if per_code[c.code] <= MAX_PER_CODE:
            kept.append(c)
    checkpoints = kept
    checkpoints = checkpoints[:MAX_CHECKPOINTS] or fallback_checkpoints(cards)

    # 보호구·공구는 오늘 작업 코드(건축·설비·사다리·공구 등)에서 뽑는다. 이동·출퇴근·사무 코드까지 넣으면 매일 같은 긴 목록이 된다
    specific = [c for c in cards if not c.code.startswith(GENERIC_PREFIX) or c.code in WORK_COMMON] or cards
    texts = [plan_text(plan)] + [
        f"{i['hazard']} {' '.join(i['measures'])}" for c in specific for i in c.items
    ] + [table[c.code].hazard_info for c in specific]
    tools = _uniq(t for c in specific for t in tools_from(table[c.code].hazard_info))[:TOOL_MAX]
    ppe = ppe_from(texts)
    result = BriefingResult(
        id=uuid.uuid4().hex, plan=plan, codes=cards, unknown_codes=unknown,
        step_review=_grounded(_opinions(data.get("step_review"), known), known + related),
        safety_review=_opinions(data.get("safety_review"), known),
        ppe=ppe, tools=tools, checkpoints=checkpoints,
    )
    result.script_parts, result.script_steps = script_segments(llm, plan, checkpoints, ppe)
    try:  # 다른 현장의 실제 사고 (공공데이터, 코드별 검색어로 결정적으로 고름). 자료가 없거나 깨져도 브리핑은 진행
        result.cases = similar_cases(result)
    except Exception:  # noqa: BLE001
        log.exception("사고사례 고르기 실패")
    return result
