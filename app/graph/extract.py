"""청크가 직접 설명하는 개념(절차·설비·용어)을 뽑는다 (그래프 색인 단계).

매뉴얼은 어떤 섹션이 "제1종 방호를 하여야 한다"처럼 이름만 부르고, 방법은 다른 섹션("열차 방호의 종류")이
설명하는 구조가 많다. 청크마다 "이 글이 방법·구성·기준을 직접 설명하는 대상"(defines)을 뽑아 두면,
그 이름이 나오는 다른 섹션에서 이 청크로 엣지를 이을 수 있다(store.build_links).
"""

import json
import logging

from app.generation.llm import LLM
from app.schemas import Chunk

log = logging.getLogger(__name__)

# requires는 그래프에 쓰지 않는다. defines만 물으면 14b가 "방호를 하여야 한다"처럼 지시만 한 섹션도
# 그 방호를 설명한다고 답해서(검증함), 둘을 나눠 적게 해 구분하도록 한다.
# 예시를 승강기 매뉴얼로 든 이유: 실제 매뉴얼 문장을 예시로 쓰면 도메인을 바꿀 때 다시 써야 한다.
EXTRACT_PROMPT = """당신은 매뉴얼의 한 섹션을 읽고, 이 섹션이 무엇을 직접 설명하고 무엇을 다른 섹션에 맡기는지 정리하는 역할입니다.

defines — 이 섹션이 방법·구성·기준을 직접 풀어서 설명하는 절차·설비·용어.
  · 섹션 제목이 가리키는 대상. 제목이 "정전 시 수동 구출 절차"처럼 조건이 붙어 있으면 핵심 대상 "수동 구출 절차"만 적습니다.
  · "(2) 수동 구출 절차 1) … 2) …"처럼 항목 제목을 달고 그 아래에 방법을 적은 대상
  · "~란 …을 말한다", "~ 버튼은 …하는 역할을 한다"처럼 뜻이나 기능을 풀이한 대상
requires — 이 섹션이 "~를 한다 / 취급한다 / 사용한다 / 설치한다"라고 이름만 부르고, 어떻게 하는지는 적지 않은 절차·설비.
  · 이름 뒤에 방법 설명이 이어지지 않으면 defines가 아니라 requires입니다.

규칙:
1. 제목이나 본문에 나온 표현 그대로, 짧은 명사구(2~15자)로 씁니다. 바꿔 말하거나 요약하지 않습니다.
2. 사람·기관·장소와 보고, 통보, 안내 방송, 정차, 운전, 확인 같은 일반 행위는 넣지 않습니다.
3. 한 개념을 양쪽에 함께 넣지 않습니다. 없으면 빈 목록으로 둡니다. 각 목록은 최대 12개.

예시 1
섹션: 3.2 정전 시 조치
(1) 관리자에게 보고한다.
(2) 갇힌 승객이 있으면 수동 구출 절차에 따라 구출한다.
(3) 장시간 정전이 예상되면 비상 발전기를 기동한다.
답: {"defines": ["정전 시 조치"], "requires": ["수동 구출 절차", "비상 발전기"]}

예시 2
섹션: 3.5 구출 방법
(1) 수동 구출 절차
1) 주 전원을 차단한다.
2) 브레이크 개방 레버를 당겨 카를 가까운 층으로 내린다.
(2) 비상 통화
1) 인터폰으로 승객 상태를 확인한다.
답: {"defines": ["수동 구출 절차", "비상 통화"], "requires": ["브레이크 개방 레버"]}

JSON으로만 답합니다: {"defines": ["..."], "requires": ["..."]}"""

MAX_NAMES = 12  # 8이면 항목이 많은 섹션(승강장 안전문 구성)에서 뒤쪽 항목이 잘린다
# maxItems가 없으면 항목이 나열된 청크(보고서 서식 목록 등)에서 모델이 목록을 끝내지 못하고 타임아웃까지 생성한다(겪음)
_NAMES = {"type": "array", "items": {"type": "string"}, "maxItems": MAX_NAMES}
SCHEMA = {"type": "object", "properties": {"defines": _NAMES, "requires": _NAMES}, "required": ["defines", "requires"]}


def extract_concepts(llm: LLM, chunk: Chunk) -> dict | None:
    """{"defines": [...]} 또는 실패 시 None (그 청크는 설명하는 개념 없이 넘어간다)."""
    user = f"섹션: {chunk.section_no or ''} {chunk.section_title or ''}\n{chunk.text}"
    try:
        names = json.loads(llm.chat([{"role": "system", "content": EXTRACT_PROMPT}, {"role": "user", "content": user}], format=SCHEMA)).get("defines")
    except (json.JSONDecodeError, AttributeError, TypeError) as e:
        log.warning("개념 추출 실패 %s: %s", chunk.chunk_id, e)
        return None
    out = []
    for n in names if isinstance(names, list) else []:
        if isinstance(n, str) and n.strip() and n.strip() not in out:
            out.append(n.strip())
    return {"defines": out[:MAX_NAMES]}
