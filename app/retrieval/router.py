"""질의 라우팅: 에러코드 질의인지, 챗봇 자신에 대한 질문인지, 일반 매뉴얼 질의인지 판별한다.

에러코드 데이터는 아직 없으므로(2단계) 지금은 판별 결과를 BM25 가중치에만 반영한다.
에러코드 문서가 색인되면 `conditions`에 error_code 필터를 추가해 정확 매칭을 우선한다.
"""

import re
from dataclasses import dataclass, field

# 예: CH05, E5, E-12, F3, P1, H0A, "에러코드 05". 한글 조사가 바로 붙는 "PT101번", "pt101이"도 잡도록
# \b 대신 영숫자 경계를 쓴다(파이썬 \b는 한글도 단어 문자로 본다). "고장 2대"·"알람 3회"의 숫자는 코드가 아니다.
ERROR_CODE_RE = re.compile(
    r"(?<![A-Za-z0-9])([A-Za-z]{1,3}-?\d{1,4}[A-Za-z]?)(?![A-Za-z0-9])"
    r"|(?:에러|오류|고장|알람)\s*(?:코드)?\s*[:#]?\s*(\d{1,4})"
    r"(?![\d.]|\s*(?:대|회|차|건|분|초|시간|개|량|명|km|m|도|℃|단|등급|호))"
)
# "PT 101"처럼 띄어 쓴 코드. "DC 100V"·"MR 5" 같은 표현과 구분할 수 없어 고장코드 표에 있을 때만 코드로 본다(route의 is_code)
SPACED_CODE_RE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{2,3})\s(\d{2,3})(?![A-Za-z0-9])")
# 영문+숫자라도 에러코드가 아닌 흔한 표현
NOT_CODES = {"ktx", "srt", "psd", "ctc", "atp", "ats", "atc", "lg", "hmi", "kh-300", "kh300", "em-200", "em200"}
NOT_CODES |= {f"m0{i}" for i in range(1, 10)} | {f"f0{i}" for i in range(1, 10)}  # 매뉴얼 ID(M01)·양식 ID(F01)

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
META_STANDALONE_RE = re.compile(r"(?:뭘|뭐를|무엇을|뭐)\s*물어|(?:뭘|뭐를|무엇을)\s*물|(?:어떤|무슨)\s*(?:질문|기능)|질문\s*예시")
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
    r"|소화|통화장치|제동|출입문|차량|역사|관제"
    # 임의 생성 매뉴얼(M01~M07) 설비·규정 어휘. 이게 없으면 "엘리베이터에 갇혔어"가 후속 질문으로 오인돼 직전 질문이 붙는다
    r"|판토|팬터|vcb|(?<![a-z])(?:ci|mr|dcu)(?![a-z])|변압기|주변환|견인|공기\s*압축기|mr\s*압|축전지|siv|tcms|공조|에어컨|냉방|구원"
    r"|급전|변전|애자|단전|접지|발전기|정전|선로전환기|전환기|궤도|(?<!코)레일|분기기|신호기|atp|발리스|연동|폐색|수신호"
    r"|낙석|좌굴|노반|교량|승강기|엘리베이터|에스컬레이터|안전문|스크린\s*도어|수신반|유도등"
    r"|보고|경위서|감시원|보호구|인수\s*인계|점검|판정|차륜",
    re.I,
)

# 되묻기: "설비가 고장났을 때 어떻게 해?"처럼 무엇이 고장났는지 없는 질문은 검색 1위(예: 승강장 안전문)로
# 짐작해 답하게 된다. 일반어(VAGUE)만 있고 구체적인 설비·상황(SPECIFIC)이 없으면 되묻는다.
# ponytail: 어휘 목록 기반. 코레일 매뉴얼을 받으면 섹션 제목에서 설비명을 뽑아 SPECIFIC을 보강할 것
# "이상"은 "5 이상"(以上)과 헷갈리므로 "이상해/이상한/이상이 있"(異常)만 본다
VAGUE_RE = re.compile(
    r"설비|장비|기계|시설|기기|장치|고장|이상(?:해|하|한|이\s*있|이\s*생)|장애|문제|안\s*돼|작동"
    r"|도와|급해|큰일|살려|sos",  # "도와줘"만 있는 입력을 검색하면 엉뚱한 섹션이 나온다
    re.I,
)
SPECIFIC_RE = re.compile(
    r"승강장|안전문|psd|스크린\s*도어|출입문|도어|제동|브레이크|전차선|팬터|판토|집전|신호|선로|궤도|분기기|건널목"
    r"|운전실|운전대|열차|차량|전동차|기관차|객차|화차|동력차|화재|연기|불(?:이|나|났|붙)|탈선|충돌|정전|급전|단전"
    r"|터널|교량|지하\s*구간|지진|폭풍|강풍|풍속|폭우|폭설|호우|침수|구원|방호|무선|통신|통화|허가증|인터록|atp|ats|atc|ctc|hmi|tcms"
    r"|에어컨|냉방|난방|환기|조명|승강기|엘리베이터|에스컬레이터|변전|전원|축전지|배터리|공기\s*압축기|컴프레서"
    r"|대차|차축|주행|판넬|배전반|소화기|비상\s*(?:정지|통화|벨|버튼|경고등)|경고등|역사|사상|인명|승객|여객"
    r"|vcb|(?<![a-z])(?:ci|mr|dcu)(?![a-z])|변압기|주변환|견인|siv|공조|애자|발전기|전환기|(?<!코)레일|발리스|연동|폐색|낙석|좌굴|노반|수신반|유도등",
    re.I,
)


# 보고서·문서 작성 요청("화재 조치 보고서 작성해줘", "워드로 만들어줘"). "보고서 작성 절차는?" 같은 매뉴얼 질문과
# 구분하려고 문서 어휘와 요청형 어미가 함께 있을 때만 본다.
# ponytail: 어휘·어미 기반. 오탐이 보이면 LLM 의도 분류로 바꿀 것
# "상부 보고용으로"의 '보고'가 검색어에 남으면 '사고 즉시 보고' 섹션이 사고 조치 절차보다 앞선다
REPORT_DOC_RE = re.compile(
    r"(?:상부\s*)?보고용(?:으로)?|보고서|경위서|일지|계획서|인수\s*인계서?|리포트|레포트|워드|word|docx|마크다운|문서", re.I
)
REPORT_ASK_RE = re.compile(
    r"(?:작성|만들|써|쓰|생성|정리|뽑|내보내|출력|변환)\S*\s?(?:줘|주세요|줄래|주라|달라|봐|볼래|하자|부탁)"
)


# 음성 인식·오타로 자주 틀리는 설비 용어. 발음이 같은 "화제"(話題)는 이 챗봇에서 사실상 "화재"다.
# ponytail: 고정 목록. 피드백(👎)·찾지 못한 질문 로그에서 새 오타가 보이면 여기에 추가할 것
TERM_FIXES: list[tuple[re.Pattern, str]] = [
    (re.compile(r"화제"), "화재"),
    (re.compile(r"판토그라프|판토그레프|팬터그래프|팬토그래프|판타그래프|판토\s+그래프|pantograph", re.I), "판토그래프"),
    (re.compile(r"팬토(?!그)|팬터(?!그)"), "판토"),
    (re.compile(r"엘레베이터|엘리베이타|엘레베이타|엘베(?!이)"), "엘리베이터"),
    (re.compile(r"에스카레이터|에스컬레이타|에스카레이타|에스컬(?!레)"), "에스컬레이터"),
    (re.compile(r"브레끼|브레키"), "브레이크"),
    (re.compile(r"[컴콤]프레[서샤셔]"), "공기압축기"),
    (re.compile(r"밧데리|바테리|배터리"), "축전지"),
    (re.compile(r"에어콘"), "에어컨"),
    (re.compile(r"선로\s*전한기|선로\s*전환긔"), "선로전환기"),
    (re.compile(r"전차썬|전차 선이"), "전차선이"),
    (re.compile(r"탈썬"), "탈선"),
    # 매뉴얼 용어는 '승강장 안전문'. "스크린도어"만으로는 차량 출입문(M01 5.1)이 먼저 걸린다
    (re.compile(r"(?<!승강장 안전문\()스크린\s*도[어아]"), "승강장 안전문(스크린도어)"),
]


def fix_terms(question: str) -> str:
    for rx, right in TERM_FIXES:
        question = rx.sub(right, question)
    return question


def is_report(question: str) -> bool:
    return bool(REPORT_DOC_RE.search(question) and REPORT_ASK_RE.search(question))


def strip_report(question: str) -> str:
    """검색어에서 '보고서 작성해줘' 같은 요청 표현을 뺀다 (남는 게 보고서 주제)."""
    return REPORT_ASK_RE.sub(" ", REPORT_DOC_RE.sub(" ", question)).strip()


# 보고서 양식 (Data/raw/synthetic/forms/F0x_*.docx). 위에서부터 먼저 맞는 것. 아무것도 없으면 F01 장애보고서.
FORM_RES = [
    ("F02", re.compile(r"경위서")),
    ("F03", re.compile(r"점검\s*일지|일일\s*점검")),
    ("F04", re.compile(r"작업\s*계획")),
    ("F05", re.compile(r"인수\s*인계")),
    # 사고·장애 어휘 없이 요약·검토를 청하면 일반 검토보고서 (올린 계약서·규정 등)
    ("F00", re.compile(r"^(?!.*(?:장애|고장|사고|화재|탈선|정전|사상)).*(?:요약|검토|분석|현황|브리핑|비교)", re.S)),
]


def report_form(question: str) -> str:
    return next((f for f, rx in FORM_RES if rx.search(question)), "F01")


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
    kind: str  # "report" | "error_code" | "meta" | "clarify" | "manual"
    error_codes: list[str] = field(default_factory=list)
    dense_weight: float = 1.0
    sparse_weight: float = 1.0
    conditions: dict[str, str] = field(default_factory=dict)
    org_hint: str | None = None  # 질문에 기관명이 있으면 다른 기관 섹션을 검색 순위에서 내린다 (hybrid.py)
    form: str | None = None  # kind="report"의 양식 F01~F05
    # 아래는 질의 처리 중(ChatService.prepare) 채운다
    answer: str | None = None  # 검색·LLM 없이 정해진 답 (에러코드 표 행)
    weak: bool = False  # 근거 선택이 아무것도 못 고름 → '근거 부족' 경고
    statement: str | None = None  # kind="report"의 사용자 진술 (보고서 사실 확인 기준)


# 문서의 org 메타데이터 값으로 정규화한다 (chunker.py가 section_path에서 뽑는 값과 같아야 함)
ORG_ALIASES = {
    "한국철도공사": re.compile(r"한국철도공사|코레일|korail|철도공사", re.I),
    "서울교통공사": re.compile(r"서울교통공사|서울\s*메트로|서울\s*지하철"),
}


def org_hint(question: str) -> str | None:
    found = [org for org, rx in ORG_ALIASES.items() if rx.search(question)]
    return found[0] if len(found) == 1 else None  # 두 기관을 비교하는 질문이면 힌트를 주지 않는다


def route(question: str, org: str | None = None, has_error_code_docs: bool = False, is_code=None) -> Route:
    """is_code: 코드 문자열 → 고장코드 표에 있는지 (띄어 쓴 "PT 101" 확인용). 없으면 띄어 쓴 코드는 보지 않는다."""
    codes = []
    for m in ERROR_CODE_RE.finditer(question):
        code = (m.group(1) or m.group(2) or "").upper()
        if code and code.lower() not in NOT_CODES and any(ch.isdigit() for ch in code):
            codes.append(code)
    if is_code is not None:
        codes += [c for m in SPACED_CODE_RE.finditer(question) if is_code(c := f"{m[1]}{m[2]}".upper())]

    conditions = {"org": org} if org else {}
    if is_report(question):
        # 보고서는 코레일 직원이 상부에 올리는 문서다. 기관을 말하지 않으면 한국철도공사 규정을 앞세운다
        hint = None if org else (org_hint(question) or "한국철도공사")
        return Route(kind="report", conditions=conditions, org_hint=hint, form=report_form(question))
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
