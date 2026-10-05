import json

from app.generation.chat import ChatService
from app.generation.prompts import CLARIFY_ANSWER
from app.generation.rewriter import QueryRewriter, Rewrite
from app.schemas import Chunk


def chunk(sec: str) -> Chunk:
    return Chunk(chunk_id=f"d:{sec}:0", doc_id="d", source_file="d.pdf", page_start=1, page_end=1,
                 section_no=sec, section_title="t", section_path=f"2장 > {sec}", text=f"{sec} 본문")


class ScriptedLLM:
    model = "fake"

    def __init__(self, rewrite_reply: str, answer: str = "답 [1]"):
        self.rewrite_reply = rewrite_reply
        self.answer = answer
        self.calls: list[list[dict]] = []

    def chat(self, messages, format=None):
        self.calls.append(messages)
        return self.rewrite_reply if format is not None else self.answer


class Retr:
    def __init__(self):
        self.calls = []

    def retrieve(self, query, rt, top_k=None, mode="hybrid"):
        self.calls.append(("one", [query], None))
        return [(chunk("2.3.4.3"), 0.03)]

    def retrieve_many(self, queries, rt, top_k=None, weights=None):
        self.calls.append(("many", queries, weights))
        return [(chunk("2.3.4.3"), 0.03)]


def reply(query="운행 중 열차에서 화재 발생 시 조치", keywords=("화재",), followup=False) -> str:
    return json.dumps({"query": query, "keywords": list(keywords), "followup": followup}, ensure_ascii=False)


HISTORY = [{"role": "user", "content": "코레일 열차 방호 종류"}, {"role": "assistant", "content": "답"}]


def test_rewrite_text_appends_only_new_keywords():
    assert Rewrite("열차 화재 조치", ["화재", "대피"], False).text == "열차 화재 조치 대피"


def test_parses_reply_and_ignores_followup_without_history():
    rw = QueryRewriter(ScriptedLLM(reply(followup=True))).rewrite("타는 냄새가 나요", [])
    assert rw.query == "운행 중 열차에서 화재 발생 시 조치"
    assert rw.followup is False  # 앞 질문이 없으면 후속일 수 없다


def test_marks_previous_question_as_reference_only():
    llm = ScriptedLLM(reply())
    QueryRewriter(llm).rewrite("서울교통공사는요?", HISTORY)
    user = llm.calls[-1][-1]["content"]
    assert "참고만" in user and user.rstrip().endswith("서울교통공사는요?")


def test_titles_go_into_prompt():
    llm = ScriptedLLM(reply())
    QueryRewriter(llm, titles=["열차 화재 발생 시 조치"]).rewrite("q", [])
    assert "- 열차 화재 발생 시 조치" in llm.calls[-1][0]["content"]


def test_returns_none_on_bad_output():
    for bad in ("not json", json.dumps({"keywords": []}), reply(query="  ")):
        rw = QueryRewriter(ScriptedLLM(bad))
        assert rw.rewrite("q", []) is None
        assert rw.stats["parse_fail"] == 1


def test_service_searches_original_and_rewrite():
    llm = ScriptedLLM(reply())
    retr = Retr()
    svc = ChatService(retr, llm, rewriter=QueryRewriter(llm))
    svc.answer("저기요 객실에서 타는 냄새 난대요")
    kind, queries, weights = retr.calls[-1]
    assert kind == "many" and queries == ["저기요 객실에서 타는 냄새 난대요", "운행 중 열차에서 화재 발생 시 조치"]
    assert len(weights) == 2 and weights[1] == 1.0


def test_rewriter_decides_followup_instead_of_regex():
    """정규식은 설비 어휘가 없으면 후속으로 보지만(스크린도어는 DOMAIN_RE에 없음), 재작성기가 새 주제라고 하면 붙이지 않는다."""
    llm = ScriptedLLM(reply(query="스크린도어 인터록 무시 버튼", followup=False))
    svc = ChatService(Retr(), llm, rewriter=QueryRewriter(llm))
    assert svc._search_query("스크린도어 인터록 무시 버튼은 뭐야?", HISTORY).startswith("코레일")
    sq, _ = svc.search_queries("스크린도어 인터록 무시 버튼은 뭐야?", HISTORY)
    assert sq == "스크린도어 인터록 무시 버튼은 뭐야?"


def test_followup_keeps_previous_question_in_prompt():
    llm = ScriptedLLM(reply(query="서울교통공사 열차 방호 종류", followup=True))
    svc = ChatService(Retr(), llm, rewriter=QueryRewriter(llm))
    svc.sessions.append("s", "코레일 열차 방호 종류", "답")
    _, _, _, messages = svc.prepare("서울교통공사는요?", "s", None, None)
    assert "앞 질문: 코레일 열차 방호 종류" in messages[-1]["content"]


def test_answer_to_clarification_is_always_joined():
    llm = ScriptedLLM(reply(query="승강장 안전문 고장", followup=False))
    svc = ChatService(Retr(), llm, rewriter=QueryRewriter(llm))
    history = [{"role": "user", "content": "설비가 고장났어"}, {"role": "assistant", "content": CLARIFY_ANSWER}]
    sq, _ = svc.search_queries("승강장 안전문", history)
    assert sq == "설비가 고장났어 승강장 안전문"


def test_falls_back_to_regex_when_rewrite_fails():
    llm = ScriptedLLM("not json")
    retr = Retr()
    svc = ChatService(retr, llm, rewriter=QueryRewriter(llm))
    svc.sessions.append("s", "코레일 열차 방호 종류", "답")
    svc.answer("서울교통공사는요?", "s")
    assert retr.calls[-1][:2] == ("one", ["코레일 열차 방호 종류 서울교통공사는요?"])
