import json

from app.generation.chat import ChatService
from app.generation.selector import EvidenceSelector
from app.schemas import Chunk


def chunk(sec: str, part: int = 0, title: str = "t") -> Chunk:
    return Chunk(chunk_id=f"d:{sec}:{part}", doc_id="d", source_file="d.pdf", page_start=1, page_end=1,
                 section_no=sec, section_title=title, section_path=f"2장 > {sec} {title}", text=f"{sec} 본문")


class ScriptedLLM:
    model = "fake"

    def __init__(self, select_reply: str, answer: str = "답 [1]"):
        self.select_reply = select_reply
        self.answer = answer
        self.calls: list[list[dict]] = []

    def chat(self, messages, format=None):
        self.calls.append(messages)
        return self.select_reply if format is not None else self.answer


HITS = [(chunk("2.7.3.5", title="승강장에서 장시간 정차 시"), 0.03), (chunk("2.7.3.4", title="터널에 정차 시"), 0.02),
        (chunk("2.7.3.2"), 0.01), (chunk("2.7.3.5", 1), 0.005)]


def test_keeps_only_selected_and_same_section_parts():
    sel = EvidenceSelector(ScriptedLLM(json.dumps({"ids": [1]})))
    picked = sel.select("승강장 정전", HITS)
    assert [c.chunk_id for c, _ in picked] == ["d:2.7.3.5:0", "d:2.7.3.5:1"]


def test_order_follows_selection_and_ignores_invalid_ids():
    sel = EvidenceSelector(ScriptedLLM(json.dumps({"ids": [3, 99, 3, 0, "x"]})))
    assert [c.section_no for c, _ in sel.select("q", HITS)] == ["2.7.3.2"]


def test_falls_back_to_all_hits_on_bad_or_empty_output():
    assert EvidenceSelector(ScriptedLLM("not json")).select("q", HITS) == HITS
    assert EvidenceSelector(ScriptedLLM(json.dumps({"ids": []}))).select("q", HITS) == HITS


def test_counts_fallbacks_for_eval():
    bad, empty, ok = (EvidenceSelector(ScriptedLLM(r)) for r in ("not json", json.dumps({"ids": [99]}), json.dumps({"ids": [1]})))
    for sel in (bad, empty, ok):
        sel.select("q", HITS)
        sel.select("q", HITS[:1])  # 후보 1개면 LLM을 부르지 않아 집계하지 않음
    assert bad.stats == {"calls": 1, "parse_fail": 1, "empty": 0, "cross_doc_dropped": 0}
    assert empty.stats == {"calls": 1, "parse_fail": 0, "empty": 1, "cross_doc_dropped": 0}
    assert ok.stats == {"calls": 1, "parse_fail": 0, "empty": 0, "cross_doc_dropped": 0}


def test_drops_supplements_from_other_documents():
    """문서가 다르면 같은 상황이라도 기준이 다를 수 있어(축전지 74V·84V) 첫 근거의 문서만 남긴다."""
    other = chunk("6.2", title="축전지").model_copy(update={"chunk_id": "m:6.2:0", "doc_id": "m"})
    same_no = chunk("2.7.3.3").model_copy(update={"chunk_id": "m:2.7.3.3:0", "doc_id": "m"})
    hits = [*HITS, (other, 0.004), (same_no, 0.003)]
    sel = EvidenceSelector(ScriptedLLM(json.dumps({"ids": [3, 5]})))
    assert [c.chunk_id for c, _ in sel.select("q", hits)] == ["d:2.7.3.2:0"]
    assert sel.stats["cross_doc_dropped"] == 1


def test_service_passes_only_selected_evidence_to_answer():
    class Retr:
        def retrieve(self, *a, **k):
            return HITS

    llm = ScriptedLLM(json.dumps({"ids": [1]}))
    svc = ChatService(Retr(), llm, selector=EvidenceSelector(llm))
    _, _, hits, _ = svc.answer("정전으로 승강장에 오래 정차하면?")
    answer_prompt = llm.calls[-1][-1]["content"]
    assert "터널에 정차 시" not in answer_prompt  # 혼동 근거가 답변 단계에 들어가지 않음
    assert {c.section_no for c, _ in hits} == {"2.7.3.5"}


def test_retries_once_when_not_found_despite_selected_evidence():
    from app.generation.prompts import NOT_FOUND

    class Retr:
        def retrieve(self, *a, **k):
            return HITS

    class FlakyLLM(ScriptedLLM):
        def chat(self, messages, format=None):
            self.calls.append(messages)
            if format is not None:
                return self.select_reply
            return NOT_FOUND if len([m for m in self.calls if m[-1]["role"] == "user"]) <= 2 else "1. 정차 [2.7.3.5]"

    llm = FlakyLLM(json.dumps({"ids": [1]}))
    _, _, _, text = ChatService(Retr(), llm, selector=EvidenceSelector(llm)).answer("정전으로 승강장에 오래 정차하면?")
    assert text == "1. 정차 [1]"  # 재확인 답 + 절 번호 인용을 [n]으로


def test_fix_cites():
    from app.generation.chat import fix_cites
    hits = [(chunk("6.2"), 0), (chunk("6.3"), 0)]
    assert fix_cites("가 [6.3.3] 나 [근거 1] 다 [1] 라 [ ] 마 [9.9]", hits) == "가 [2] 나 [1] 다 [1] 라 [ ] 마 [9.9]"
