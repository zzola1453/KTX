"""근거 선택 단계 (섹션 혼동 방지).

비슷한 상황의 근거(예: '터널 내 정차'와 '승강장 정차', 한국철도공사와 서울교통공사)를 한꺼번에 받으면
LLM이 내용을 섞어 답한다. 답변 전에 LLM이 질문 상황에 정확히 맞는 섹션만 고르게 하고,
답변 단계에는 고른 근거만 넘긴다.
"""

import json
import logging

from app.generation.llm import LLM
from app.schemas import Chunk

log = logging.getLogger(__name__)

SELECT_PROMPT = """당신은 철도 매뉴얼 검색 결과에서 질문에 답할 근거를 고르는 역할입니다.
후보마다 적용 상황(섹션 제목), 기관, 내용 앞부분이 주어집니다.

선택 규칙:
1. 질문의 상황(장소·설비·사건), 주체(기관사·차장·역장·관제사), 기관(한국철도공사·서울교통공사)에 정확히 해당하는 후보만 고릅니다.
2. 비슷하지만 상황·기관·주체가 다른 후보는 제외합니다. 예: 질문이 '승강장'이면 '터널' 섹션 제외, 질문이 '서울교통공사'면 '한국철도공사' 섹션 제외.
3. 질문이 '보고'(누구에게·언제까지·어떻게 보고)를 물으면 현장 조치 절차가 아니라 보고 규정(보고 시한·보고 체계) 후보를 고릅니다. 예: '화재 나면 어떻게 보고해?' → '즉시보고 대상 및 시한', '보고 체계'.
4. 질문에 기관이 없으면 기관 구분 없이 가장 직접 답하는 후보를 고릅니다.
5. 가장 직접 답하는 후보를 먼저 쓰고, 꼭 필요한 보충 후보만 더합니다(최대 3개).
6. 맞는 후보가 없으면 빈 목록을 반환합니다.

JSON으로만 답합니다: {"ids": [후보 번호, ...]}"""

SCHEMA = {
    "type": "object",
    "properties": {"ids": {"type": "array", "items": {"type": "integer"}}},
    "required": ["ids"],
}

PREVIEW_CHARS = 220
MAX_SELECT = 3


def format_candidates(chunks: list[Chunk]) -> str:
    lines = []
    for i, c in enumerate(chunks, 1):
        preview = c.text[:PREVIEW_CHARS].replace("\n", " / ")
        lines.append(f"[{i}] 상황: {c.section_path or c.section_title} | 기관: {c.org}\n    내용: {preview}")
    return "\n".join(lines)


class EvidenceSelector:
    def __init__(self, llm: LLM):
        self.llm = llm
        # fail-open 이라 실패가 답변에 드러나지 않는다. 모델 비교 평가에서 이 횟수를 함께 본다.
        self.stats = {"calls": 0, "parse_fail": 0, "empty": 0, "cross_doc_dropped": 0}

    def select(self, question: str, hits: list[tuple[Chunk, float]]) -> list[tuple[Chunk, float]]:
        """고른 근거만 반환. 선택 실패·빈 선택이면 원래 hits를 그대로 돌려준다(답변 단계에서 판단)."""
        if len(hits) <= 1:
            return hits
        self.stats["calls"] += 1
        messages = [
            {"role": "system", "content": SELECT_PROMPT},
            {"role": "user", "content": f"질문: {question}\n\n후보:\n{format_candidates([c for c, _ in hits])}"},
        ]
        try:
            ids = json.loads(self.llm.chat(messages, format=SCHEMA)).get("ids", [])
        except (json.JSONDecodeError, AttributeError, TypeError) as e:
            log.warning("근거 선택 실패, 전체 근거 사용: %s", e)
            self.stats["parse_fail"] += 1
            return hits
        picked, seen = [], set()
        for i in ids:
            if isinstance(i, int) and 1 <= i <= len(hits) and i not in seen:
                seen.add(i)
                picked.append(hits[i - 1])
        # 보충 근거는 첫 근거와 같은 문서에서만. 문서마다 같은 상황을 다른 기준으로 적어 두면(차량별 축전지 전압 74V·84V)
        # 큰 모델일수록 둘 다 관련 있다고 보고 한 답에 섞는다(qwen3:14b q36). 7b 프롬프트 규칙으로는 못 막아 코드로 거른다.
        if picked:
            doc = picked[0][0].doc_id
            kept = [h for h in picked if h[0].doc_id == doc]
            self.stats["cross_doc_dropped"] += len(picked) - len(kept)
            picked = kept
        # 같은 섹션이 여러 청크로 나뉜 경우 함께 넘긴다
        secs = {(c.doc_id, c.section_no) for c, _ in picked}
        for h in hits:
            if (h[0].doc_id, h[0].section_no) in secs and h not in picked:
                picked.append(h)
        if not picked:
            self.stats["empty"] += 1
            return hits
        return picked[: MAX_SELECT + 1]
