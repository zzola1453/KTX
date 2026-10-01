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
# 인사말만 있는 입력("안녕", "hi")은 검색할 거리가 없다. 뒤에 질문이 붙으면 전체 일치가 안 돼 평소 경로로 간다.
GREETING_RE = re.compile(
    r"\s*(?:안녕(?:하세요|하십니까)?|하이|헬로|반가워(?:요)?|반갑습니다|hi|hello|hey)[\s!~.?ㅎㅋ^]*", re.I
)
THANKS_RE = re.compile(
    r"\s*(?:고마워(?:요)?|고맙습니다|감사(?:합니다|해요)?|땡큐|thanks?|수고(?:하세요|하셨습니다|했어)?"
    r"|알겠(?:어|어요|습니다)|ok|오케이|ㅇㅋ|넵|네)[\s!~.?ㅎㅋ^]*",
    re.I,
)
# 설비·조치 어휘가 섞이면 현장 질문으로 본다. 현장 질문을 자기소개로 받아치는 쪽이 그 반대보다 훨씬 나쁘다.
DOMAIN_RE = re.compile(
    r"화재|고장|조치|열차|승강장|터널|대피|사고|에러|오류|정차|방호|운전|기관사|승무원"
    r"|지진|폭풍|강풍|구원|탈선|전차선|신호|역무|선로|안전문|psd|비상|급보|규정|절차|취급"
    r"|소화|통화장치|제동|출입문|차량|역사|관제",
    re.I,
)

# 되묻기: "설비가 고장났을 때 어떻게 해?"처럼 무엇이 고장났는지 없는 질문은 검색 1위(예: 승강장 안전문)로
# 짐작해 답하게 된다. 일반어(VAGUE)만 있고 구체적인 설비·상황(SPECIFIC)이 없으면 되묻는다.
# ponytail: 어휘 목록 기반. 코레일 매뉴얼을 받으면 섹션 제목에서 설비명을 뽑아 SPECIFIC을 보강할 것
# "이상"은 "5 이상"(以上)과 헷갈리므로 "이상해/이상한/이상이 있"(異常)만 본다
VAGUE_RE = re.compile(r"설비|장비|기계|시설|기기|장치|고장|이상(?:해|하|한|이\s*있|이\s*생)|장애|문제|안\s*돼|작동")
SPECIFIC_RE = re.compile(
    r"승강장|안전문|psd|스크린\s*도어|출입문|도어|제동|브레이크|전차선|팬터|판토|집전|신호|선로|궤도|분기기|건널목"
    r"|운전실|운전대|열차|차량|전동차|기관차|객차|화차|동력차|화재|연기|불(?:이|나|났|붙)|탈선|충돌|정전|급전|단전"
    r"|터널|교량|지하\s*구간|지진|폭풍|강풍|풍속|폭우|폭설|호우|침수|구원|방호|무선|통신|통화|허가증|인터록|atp|ats|atc|ctc|hmi|tcms"
    r"|에어컨|냉방|난방|환기|조명|승강기|엘리베이터|에스컬레이터|변전|전원|축전지|배터리|공기\s*압축기|컴프레서"
    r"|대차|차축|주행|판넬|배전반|소화기|비상\s*(?:정지|통화|벨|버튼|경고등)|경고등|역사|사상|인명|승객|여객",
    re.I,
)


def is_vague(question: str) -> bool:
    return bool(VAGUE_RE.search(question)) and not SPECIFIC_RE.search(question)


def is_meta(question: str) -> bool:
    """챗봇 자신에 대한 질문인지. 애매하면 False(= 평소 검색 경로)로 기운다."""
    if DOMAIN_RE.search(question):
        return False
    if GREETING_RE.fullmatch(question) or THANKS_RE.fullmatch(question) or META_STANDALONE_RE.search(question):
        return True
    return bool(META_SUBJECT_RE.search(question) and META_INTENT_RE.search(question))


@dataclass
class Route:
    kind: str  # "error_code" | "meta" | "clarify" | "manual"
    error_codes: list[str] = field(default_factory=list)
    dense_weight: float = 1.0
    sparse_weight: float = 1.0
    conditions: dict[str, str] = field(default_factory=dict)
    org_hint: str | None = None  # 질문에 기관명이 있으면 다른 기관 섹션을 검색 순위에서 내린다 (hybrid.py)


# 문서의 org 메타데이터 값으로 정규화한다 (chunker.py가 section_path에서 뽑는 값과 같아야 함)
ORG_ALIASES = {
    "한국철도공사": re.compile(r"한국철도공사|코레일|korail|철도공사", re.I),
    "서울교통공사": re.compile(r"서울교통공사|서울\s*메트로|서울\s*지하철"),
}


def org_hint(question: str) -> str | None:
    found = [org for org, rx in ORG_ALIASES.items() if rx.search(question)]
    return found[0] if len(found) == 1 else None  # 두 기관을 비교하는 질문이면 힌트를 주지 않는다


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
    if is_vague(question):
        return Route(kind="clarify", conditions=conditions)
    return Route(kind="manual", conditions=conditions, org_hint=None if org else org_hint(question))
