"""질의 재작성 단계 (핵심어 추출 + 문맥 보완).

현장 직원은 "저기요 지금 운행 중인데 뒤쪽 객실에서 타는 냄새 난대요 어떡하죠"처럼 묻는다.
문장 전체를 그대로 검색하면 군더더기와 일상어("타는 냄새", "전기가 나가다") 때문에 매뉴얼 용어(화재, 단전)로 쓰인
섹션을 놓친다. 동의어 사전은 적어 둔 말만 바꾸므로, 검색 전에 LLM이 핵심만 뽑아 매뉴얼 용어로 바꾼다.

같은 호출에서 후속 질문 여부도 판정한다. "서울교통공사는요?"는 앞 질문을 이어받아야 하고,
"스크린도어 인터록 무시 버튼은 뭐야?"는 앞 주제(터널 정차)와 무관하므로 붙이면 안 된다.
실패하면 None을 돌려주고 ChatService가 정규식 휴리스틱으로 돌아간다(fail-open).
"""

import json
import logging
from dataclasses import dataclass

from app.generation.llm import LLM

log = logging.getLogger(__name__)

REWRITE_PROMPT = """당신은 현장 직원의 말을 매뉴얼 검색어로 바꾸는 역할입니다.
직원은 급한 상황에서 구어체로, 군더더기를 섞어, 매뉴얼과 다른 일상어로 묻습니다.

규칙:
1. 인사·감탄·하소연(저기요, 큰일났네, 어떡하죠, ~인데요)은 버리고 무슨 상황에서 무엇을 묻는지만 남깁니다.
2. 일상어는 매뉴얼에 쓰는 용어로 바꿉니다. 예: 타는 냄새→화재, 전기가 나가다→단전, 손님→승객.
3. 질문에 있는 장소·설비·사건·주체(기관사·차장·역장·관제사)·기관은 그대로 남깁니다.
   질문에 없는 장소·설비·사건을 지어내지 않습니다. 예: '역에 서 있다'를 '터널'로 바꾸지 않습니다.
4. query는 항상 '이번 질문'을 바꾼 것입니다. 앞 질문이 주어지면 이번 질문이 앞 질문을 이어받는지 판단합니다.
   - 이어받음(followup=true): 상황·설비가 생략되어 혼자서는 무엇을 묻는지 모름. 예: "그럼 차장은?", "서울교통공사는요?"
     이때 query에 앞 질문의 상황을 채워 혼자 읽어도 뜻이 통하게 씁니다.
   - 새 주제(followup=false): 이번 질문에 앞 질문과 다른 설비·사건이 나옴. 앞 질문의 내용을 query에 섞지 않습니다.
     예: 앞 질문 "지진 경보 시 조치" → 이번 질문 "선로 전환기 장애 나면?"은 새 주제.
{vocab}
JSON으로만 답합니다:
{{"query": "매뉴얼 제목처럼 짧은 검색 문장", "keywords": ["핵심 용어", ...], "followup": true 또는 false}}"""

VOCAB_BLOCK = """5. 아래는 매뉴얼의 섹션 제목입니다. 맞는 용어가 있으면 이 표현을 씁니다(맞는 것이 없으면 무시).
{titles}
"""

SCHEMA = {
    "type": "object",
    "properties": {
        "query": {"type": "string"},
        "keywords": {"type": "array", "items": {"type": "string"}},
        "followup": {"type": "boolean"},
    },
    "required": ["query", "keywords", "followup"],
}

MAX_KEYWORDS = 6
HISTORY_TURNS = 2  # 재작성에 넘기는 앞 질문 수 (긴 이력은 작은 모델이 엉뚱한 주제를 끌어온다)


@dataclass
class Rewrite:
    query: str
    keywords: list[str]
    followup: bool

    @property
    def text(self) -> str:
        """검색에 넣을 문장: 재작성 질의 + query에 없는 핵심어"""
        extra = [k for k in self.keywords if k not in self.query]
        return " ".join([self.query, *extra]).strip()


class QueryRewriter:
    def __init__(self, llm: LLM, titles: list[str] | None = None):
        self.llm = llm
        vocab = VOCAB_BLOCK.format(titles="\n".join(f"- {t}" for t in titles)) if titles else ""
        self.prompt = REWRITE_PROMPT.format(vocab=vocab)
        # fail-open 이라 실패가 답변에 드러나지 않는다. 평가에서 이 횟수를 함께 본다.
        self.stats = {"calls": 0, "parse_fail": 0, "followup": 0}

    def rewrite(self, question: str, history: list[dict]) -> Rewrite | None:
        self.stats["calls"] += 1
        prev = [m["content"] for m in history if m["role"] == "user"][-HISTORY_TURNS:]
        # 앞 질문을 바꿔 써 버리는 실수가 있었다(검증함). 참고용 앞 질문과 바꿀 대상을 구분해 적는다.
        ctx = "[앞 질문 — 참고만 함]\n" + "\n".join(f"- {p}" for p in prev) + "\n\n" if prev else ""
        user = f"{ctx}[이번 질문 — 이것을 검색어로 바꿈]\n{question}"
        messages = [{"role": "system", "content": self.prompt}, {"role": "user", "content": user}]
        try:
            out = json.loads(self.llm.chat(messages, format=SCHEMA))
            query = str(out["query"]).strip()
            keywords = [str(k).strip() for k in out.get("keywords") or [] if str(k).strip()][:MAX_KEYWORDS]
            followup = bool(out.get("followup")) and bool(prev)
        except (json.JSONDecodeError, KeyError, AttributeError, TypeError) as e:
            log.warning("질의 재작성 실패, 원래 질문으로 검색: %s", e)
            self.stats["parse_fail"] += 1
            return None
        if not query:
            self.stats["parse_fail"] += 1
            return None
        self.stats["followup"] += followup
        return Rewrite(query, keywords, followup)
