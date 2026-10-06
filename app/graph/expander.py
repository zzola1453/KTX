"""그래프 확장 (여러 섹션을 이어야 하는 질문).

"인접선을 지장했을 때 해야 하는 방호는 어떻게 해?"의 답은 두 섹션에 걸쳐 있다. 검색은 상황 섹션("제1종 방호를
하여야 한다")만 찾고, 방법을 설명한 섹션("열차 방호의 종류")은 질문과 어휘가 달라 못 찾는다.
고른 근거에서 그래프 엣지를 따라가 설명 섹션을 후보로 모으고, LLM이 질문에 필요한 것만 골라 근거 뒤에 덧붙인다.

근거 선택(selector) 뒤에 돈다. 선택 전에 넓히면 혼동 섹션에서도 엣지를 따라가 무관한 근거가 늘어난다.
"""

import json
import logging

from app.generation.llm import LLM
from app.graph.store import ConceptGraph, Link, norm
from app.schemas import Chunk

log = logging.getLogger(__name__)

HOP_PROMPT = """당신은 철도 매뉴얼 질문에 답하려면 어떤 설명을 더 찾아봐야 하는지 고르는 역할입니다.
이미 찾은 근거 안에 이름만 나오고, 방법·구성·기준은 다른 섹션이 설명하는 항목들이 후보로 주어집니다.

선택 규칙:
1. 질문이 그 항목을 어떻게 하는지, 무엇인지, 어떤 역할·기준인지까지 묻는 경우에만 고릅니다.
2. 질문이 그 상황에서 무엇을 해야 하는지만 묻고 항목의 세부를 묻지 않으면 고르지 않습니다.
3. 질문과 상관없는 항목은 고르지 않습니다. 대부분의 질문은 고를 것이 없습니다.
4. 최대 2개.

JSON으로만 답합니다: {"ids": [후보 번호, ...]}"""

SCHEMA = {
    "type": "object",
    "properties": {"ids": {"type": "array", "items": {"type": "integer"}}},
    "required": ["ids"],
}

MAX_HOPS = 2
MENTION_CHARS = 120


def mention_line(text: str, concept: str) -> str:
    """근거 본문에서 그 개념이 나오는 줄 (LLM이 문맥을 보고 고르도록)."""
    key = norm(concept)
    for line in text.split("\n"):
        if key in norm(line):
            return line.strip()[:MENTION_CHARS]
    return ""


class GraphExpander:
    def __init__(self, graph: ConceptGraph, chunks: list[Chunk], llm: LLM):
        self.graph = graph
        self.by_id = {c.chunk_id: c for c in chunks}
        self.llm = llm
        # fail-open 이라 실패가 답변에 드러나지 않는다 (selector.stats와 같은 이유로 센다)
        self.stats = {"calls": 0, "parse_fail": 0, "added": 0}
        self.last: list[dict] = []  # 직전 질문에서 따라간 경로 (평가·디버깅용, 동시 요청에서는 믿지 말 것)

    def candidates(self, hits: list[tuple[Chunk, float]]) -> list[tuple[int, Link]]:
        """(근거 번호, 엣지) 목록. 이미 근거에 있는 섹션으로 가는 엣지는 뺀다. 같은 (설명 청크, 개념)은 한 번만."""
        have = {c.section_no for c, _ in hits}
        out, seen = [], set()
        for ref, (c, _) in enumerate(hits, 1):
            for ln in self.graph.out_links(c.chunk_id):
                dst = self.by_id.get(ln.dst)
                if dst is None or dst.section_no in have or (ln.dst, ln.concept) in seen:
                    continue
                seen.add((ln.dst, ln.concept))
                out.append((ref, ln))
        return out

    def expand(
        self, question: str, hits: list[tuple[Chunk, float]], trace: dict | None = None
    ) -> tuple[list[tuple[Chunk, float]], dict[str, str]]:
        """(근거 + 덧붙인 설명 섹션, chunk_id → 프롬프트에 적을 연결 설명). 실패하면 hits 그대로.

        trace를 주면 후보 엣지, LLM이 고른 번호, 덧붙인 결과를 적는다 (디버그 화면)."""
        self.last = []
        t = trace if trace is not None else {}
        t.update(candidates=[], picked=[], added=[], status="no_candidates")
        cands = self.candidates(hits)
        if not cands:
            return hits, {}
        self.stats["calls"] += 1
        lines = []
        for i, (ref, ln) in enumerate(cands, 1):
            src, dst = hits[ref - 1][0], self.by_id[ln.dst]
            where = mention_line(src.text, ln.concept)
            lines.append(f"[{i}] '{ln.concept}' — 근거에 나온 문장: \"{where}\"\n    설명 섹션: {dst.section_path or dst.section_title}")
            t["candidates"].append({
                "id": i, "ref": ref, "concept": ln.concept, "mention": where,
                "from": src.section_no, "from_title": src.section_title,
                "to": dst.section_no, "to_title": dst.section_title, "to_org": dst.org,
            })
        messages = [
            {"role": "system", "content": HOP_PROMPT},
            {"role": "user", "content": f"질문: {question}\n\n후보:\n" + "\n".join(lines)},
        ]
        try:
            ids = json.loads(self.llm.chat(messages, format=SCHEMA)).get("ids", [])
        except (json.JSONDecodeError, AttributeError, TypeError) as e:
            log.warning("그래프 확장 실패, 원래 근거만 사용: %s", e)
            self.stats["parse_fail"] += 1
            t["status"] = "parse_fail"
            return hits, {}
        t["picked"] = ids

        added, notes = [], {}
        for i in ids:
            if isinstance(i, int) and 1 <= i <= len(cands) and len(added) < MAX_HOPS:
                ref, ln = cands[i - 1]
                if ln.dst in notes:
                    continue
                added.append((self.by_id[ln.dst], 0.0))
                notes[ln.dst] = f"[{ref}]의 '{ln.concept}' 설명"
                self.last.append({"from": hits[ref - 1][0].section_no, "concept": ln.concept, "to": self.by_id[ln.dst].section_no})
        self.stats["added"] += len(added)
        t.update(added=list(self.last), status="added" if added else "none_picked")
        return hits + added, notes
