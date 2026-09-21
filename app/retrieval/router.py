"""질의 라우팅: 에러코드 질의인지, 일반 매뉴얼 질의인지 판별한다.

에러코드 데이터는 아직 없으므로(2단계) 지금은 판별 결과를 BM25 가중치에만 반영한다.
에러코드 문서가 색인되면 `conditions`에 error_code 필터를 추가해 정확 매칭을 우선한다.
"""

import re
from dataclasses import dataclass, field

# 예: CH05, E5, E-12, F3, P1, H0A, "에러코드 05"
ERROR_CODE_RE = re.compile(
    r"\b([A-Za-z]{1,3}-?\d{1,4}[A-Za-z]?)\b|(?:에러|오류|고장|알람)\s*(?:코드)?\s*[:#]?\s*(\d{1,4})"
)
# 영문+숫자라도 에러코드가 아닌 흔한 표현
NOT_CODES = {"ktx", "srt", "psd", "ctc", "atp", "ats", "atc", "lg", "hmi"}


@dataclass
class Route:
    kind: str  # "error_code" | "manual"
    error_codes: list[str] = field(default_factory=list)
    dense_weight: float = 1.0
    sparse_weight: float = 1.0
    conditions: dict[str, str] = field(default_factory=dict)


def route(question: str, org: str | None = None, has_error_code_docs: bool = False) -> Route:
    codes = []
    for m in ERROR_CODE_RE.finditer(question):
        code = (m.group(1) or m.group(2) or "").upper()
        if code and code.lower() not in NOT_CODES and any(ch.isdigit() for ch in code):
            codes.append(code)

    conditions = {"org": org} if org else {}
    if codes:
        r = Route(kind="error_code", error_codes=codes, dense_weight=0.7, sparse_weight=1.5, conditions=conditions)
        if has_error_code_docs:
            r.conditions = {**conditions, "doc_type": "error_code"}
        return r
    return Route(kind="manual", conditions=conditions)
