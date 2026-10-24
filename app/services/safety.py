"""답변에 붙이는 안전 경고 (A6). 질문·답변 어휘로 고위험 작업을 찾아 고정 문구를 붙인다.

경고는 답변 본문과 따로 응답의 warnings로 나가 화면이 경고 상자로 그린다(모델이 빠뜨려도 항상 보이게).
ponytail: 어휘 규칙. 코레일 안전 규정을 받으면 규정 문구로 바꾸고 섹션별 경고 메타데이터로 옮길 것
"""

import re

WEAK_EVIDENCE = "매뉴얼 근거가 부족합니다. 관제·상급자 확인 후 조치하십시오."

RULES: list[tuple[re.Pattern, str]] = [
    (re.compile(r"전차선|가선|단전|검전|접지|급전"),
     "단전·검전·접지 확인 전 전차선 접근 금지. 작업 전 관제 단전 승인과 검전·접지를 확인하십시오."),
    (re.compile(r"고압|특고압|25\s*kv|22\.9\s*kv|변전|수전|배전반|애자", re.I),
     "고압 설비입니다. 충전부 접근 금지, 절연 보호구 착용 후 승인된 인원만 취급하십시오."),
    (re.compile(r"선로\s*(?:출입|작업|진입|횡단|내)|선로에\s*(?:들어|내려)|궤도\s*작업|선로차단"),
     "선로 출입 전 선로차단 승인과 열차감시원 배치를 확인하십시오. 인접선 열차에 주의하십시오."),
    (re.compile(r"구원\s*연결|구원\s*열차|연결\s*운전"),
     "구원연결은 관제 지시에 따라 정차·제동 확인 후 시행하고, 연결 중 열차 이동을 금지하십시오."),
    (re.compile(r"(?:승강기|엘리베이터).*(?:갇|구출|구조)|(?:갇|구출|구조).*(?:승강기|엘리베이터)", re.S),
     "승강기 구출은 주전원 차단과 카 위치 확인 후 2인 이상으로 시행하십시오."),
    (re.compile(r"화재|연기|불이|불나|불났|화염"),
     "화재 시 승객 대피와 관제 급보를 우선하고, 연기 속 단독 진입을 금지하십시오."),
]


def safety_warnings(text: str) -> list[str]:
    return [msg for rx, msg in RULES if rx.search(text)]


def warnings_for(question: str, answer: str, found: bool, weak: bool) -> list[str]:
    """질문+답변으로 고위험 경고를 고르고, 근거를 못 찾았거나 근거 선택이 비었으면 '근거 부족'을 앞에 붙인다."""
    out = safety_warnings(f"{question}\n{answer}")
    if not found or weak:
        out.insert(0, WEAK_EVIDENCE)
    return out
