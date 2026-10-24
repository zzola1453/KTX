"""비상 조치 훈련(D1): 시나리오 목록과 훈련생 답안 채점.

LLM은 모범 절차의 단계마다 '답안에서 그 단계에 해당하는 부분'을 옮겨 적기만 하고, 점수·피드백은 코드가 정한다.
(7b에게 점수·피드백까지 맡기면 다 맞힌 답안도 1단계만 맞았다고 하거나 없는 위험 조치를 지어냈다.)
옮겨 적은 말이 답안에 없으면 버리고, 낱말 비교로 찾은 단계는 더한다. LLM이 실패하면 낱말 비교만 쓴다.
"""

import json
import logging
import re

from app.config import get_settings
from app.schemas import GradeResponse, ScenarioSummary
from app.services.library import manual_url

log = logging.getLogger(__name__)

GRADE_PROMPT = """당신은 철도 비상 조치 훈련 채점관입니다.
모범 절차의 단계마다 step에 그 단계 문장을 그대로 적고, quote에는 훈련생 답안에서 같은 조치를 적은 부분을 답안 글자 그대로 옮겨 적습니다.
답안의 몇 번째 줄인지는 상관없습니다. 답안 전체에서 같은 조치를 찾습니다. 표현이 달라도 같은 조치이면 해당합니다.
답안에 그 조치가 없으면 quote는 빈 문자열입니다.
모든 단계에 대해 순서대로 하나씩 JSON으로만 답합니다."""

ORDER_PENALTY = 30  # 맞힌 단계가 완전히 거꾸로면 깎는 점수


def grade_schema(n: int) -> dict:
    # 단계 문장을 먼저 다시 쓰게 한다. 번호만 주면 7b가 답안 1번 줄을 1단계에, 2번 줄을 2단계에 기계적으로 짝짓는다
    step = {"type": "object", "properties": {"step": {"type": "string"}, "quote": {"type": "string"}}, "required": ["step", "quote"]}
    return {"type": "object", "properties": {"steps": {"type": "array", "items": step, "minItems": n, "maxItems": n}}, "required": ["steps"]}


def load_scenarios() -> list[dict]:
    path = get_settings().raw_dir / "synthetic" / "training" / "scenarios.jsonl"
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text(encoding="utf-8-sig").splitlines() if l.strip()]


def summaries() -> list[ScenarioSummary]:
    return [ScenarioSummary(**{k: s.get(k) for k in ScenarioSummary.model_fields}) for s in load_scenarios()]


def _stems(text: str) -> list[str]:
    # ponytail: 조사만 대충 떼는 낱말 비교. 형태소가 필요하면 bm25.tokenize(kiwi)로
    return [w[: max(2, len(w) - 1)] for w in re.findall(r"[가-힣A-Za-z0-9]{2,}", text)]


def _stem_hit(step: str, answer: str) -> bool:
    words = _stems(step)
    return bool(words) and sum(w in answer for w in words) * 2 >= len(words)


def keyword_grade(steps: list[str], answer: str) -> list[int]:
    return [i for i, s in enumerate(steps, 1) if _stem_hit(s, answer)]


def llm_quotes(llm, scenario: dict, steps: list[str], answer: str) -> dict[int, str]:
    """{단계 번호: 답안에서 옮겨 적은 말}. 답안과 안 겹치는 인용(모범 절차를 베낌)이나
    그 단계와 낱말이 하나도 안 겹치는 인용(엉뚱한 줄을 짝지음, '모르겠습니다' 등)은 버린다."""
    numbered = "\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1))
    res = json.loads(llm.chat([
        {"role": "system", "content": GRADE_PROMPT},
        {"role": "user", "content": f"상황: {scenario.get('situation', '')}\n\n모범 절차:\n{numbered}\n\n훈련생 답안:\n{answer}"},
    ], format=grade_schema(len(steps))))
    out = {}
    for i, x in enumerate(res["steps"], 1):  # 번호는 모델이 틀리게 매기기도 해 순서를 믿는다
        q = str(x.get("quote") or "").strip()
        words = _stems(q)
        if i <= len(steps) and any(w in answer for w in words) and any(w in steps[i - 1] for w in words):
            out[i] = q
    return out


def order_ratio(quotes: dict[int, str], answer: str) -> float:
    """맞힌 단계를 답안에 적힌 위치로 줄 세웠을 때 순서가 뒤바뀐 쌍의 비율(0~1). 위치는 그대로 옮겨 적은 인용만 쓴다."""
    pos = [answer.find(q) for _, q in sorted(quotes.items())]
    pos = [p for p in pos if p >= 0]
    pairs = len(pos) * (len(pos) - 1) // 2
    return sum(a > b for i, a in enumerate(pos) for b in pos[i + 1:]) / pairs if pairs else 0.0


def feedback_text(steps: list[str], matched: list[int], disorder: float, key_points: list[str], auto: bool) -> str:
    missed = [str(i) for i in range(1, len(steps) + 1) if i not in matched]
    parts = [f"모범 절차 {len(steps)}단계 중 {len(matched)}단계를 적었습니다."]
    if missed:
        parts.append(f"빠진 단계: {', '.join(missed)}번.")
    if disorder >= 0.5:
        parts.append("조치 순서가 매뉴얼과 많이 다릅니다.")
    if key_points:
        parts.append("핵심: " + " / ".join(key_points))
    if auto:
        parts.append("(자동 채점 — 낱말 비교)")
    return " ".join(parts)


def grade(llm, scenario: dict, answer: str) -> GradeResponse:
    steps = list(scenario.get("expected_steps") or [])
    matched, disorder, auto = set(keyword_grade(steps, answer)), 0.0, False
    try:
        quotes = llm_quotes(llm, scenario, steps, answer)
        matched |= quotes.keys()
        disorder = order_ratio(quotes, answer)
    except Exception as e:  # noqa: BLE001 — Ollama가 없거나 JSON이 깨져도 채점은 돌려준다
        log.warning("LLM 채점 실패, 낱말 비교로 채점: %s", e)
        auto = True
    matched = sorted(matched)
    score = round(100 * len(matched) / len(steps)) if steps else 0
    score = max(0, score - round(ORDER_PENALTY * disorder))
    ref = scenario.get("manual_ref")
    return GradeResponse(
        score=score,
        matched=[steps[i - 1] for i in matched],
        missed=[s for i, s in enumerate(steps, 1) if i not in matched],
        feedback=feedback_text(steps, matched, disorder, list(scenario.get("key_points") or []), auto),
        expected_steps=steps,
        manual_ref=ref,
        url=manual_url(ref),
    )
