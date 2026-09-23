"""질의 라우팅: 에러코드 질의인지, 챗봇 자신에 대한 질문인지, 일반 매뉴얼 질의인지 판별한다.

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

# 챗봇 자신에 대한 질문("너 뭐야?", "뭘 물어볼 수 있어?")은 검색·생성을 거치지 않고 고정 답변으로 처리한다.
# 주어가 챗봇 자신이고(META_SUBJECT) 정체·기능을 묻는 의도이며(META_INTENT) 설비 어휘가 없을 때(DOMAIN)만 메타로 본다.
# 한글에는 단어 경계가 없어 "터널"의 "너"처럼 오탐이 나므로 주어 패턴은 앞에 공백·문장 시작을 요구한다.
META_SUBJECT_RE = re.compile(
    r"(?:^|[\s,])(?:너|넌|니|당신|챗봇|봇|코레일챗|ko-?chat|이\s*(?:챗봇|봇|시스템|서비스|ai))", re.I
)
META_INTENT_RE = re.compile(
    r"(?:뭐야|뭐니|뭐임|뭐냐|뭔가요|누구|정체|소개|어떤\s*(?:챗봇|봇|ai|서비스|시스템|거)"
    r"|기능|할\s*수\s*있|뭘\s*물|무엇을\s*물|사용법|어떻게\s*(?:쓰|사용))",
    re.I,
)
# 주어가 생략돼도 챗봇에게 묻는 게 분명한 표현. 한국어는 주어 생략이 흔해 이것만으로 메타로 본다.
META_STANDALONE_RE = re.compile(r"(?:뭘|뭐를|무엇을)\s*물|(?:어떤|무슨)\s*질문|질문\s*예시")
# 설비·조치 어휘가 섞이면 현장 질문으로 본다. 현장 질문을 자기소개로 받아치는 쪽이 그 반대보다 훨씬 나쁘다.
DOMAIN_RE = re.compile(
    r"화재|고장|조치|열차|승강장|터널|대피|사고|에러|오류|정차|방호|운전|기관사|승무원"
    r"|지진|폭풍|강풍|구원|탈선|전차선|신호|역무|선로|안전문|psd|비상|급보|규정|절차|취급"
    r"|소화|통화장치|제동|출입문|차량|역사|관제",
    re.I,
)


def is_meta(question: str) -> bool:
    """챗봇 자신에 대한 질문인지. 애매하면 False(= 평소 검색 경로)로 기운다."""
    if DOMAIN_RE.search(question):
        return False
    if META_STANDALONE_RE.search(question):
        return True
    return bool(META_SUBJECT_RE.search(question) and META_INTENT_RE.search(question))


@dataclass
class Route:
    kind: str  # "error_code" | "meta" | "manual"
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
    if is_meta(question):
        return Route(kind="meta", conditions=conditions)
    return Route(kind="manual", conditions=conditions)
