"""외부 서비스 없이 API 계약만 검증한다 (Retriever·LLM을 가짜로 대체)."""

import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.generation.chat import ChatService
from app.generation.prompts import META_ANSWER, NOT_FOUND
from app.schemas import Chunk


def chunk(i: int) -> Chunk:
    return Chunk(
        chunk_id=f"d:2.3.4.{i}:0", doc_id="d", source_file="d.pdf", page_start=50, page_end=50,
        page_label="2-28", section_no=f"2.3.4.{i}", section_title="화재", section_path=f"2장 > 2.3.4.{i}",
        text=f"본문 {i}",
    )


class FakeRetriever:
    def retrieve(self, query, rt, top_k=None, mode="hybrid"):
        return [(chunk(1), 0.03), (chunk(2), 0.02), (chunk(3), 0.01)]


class FakeLLM:
    model = "fake"

    def __init__(self, answer):
        self.answer = answer

    def chat(self, messages):
        return self.answer

    def stream(self, messages):
        yield from self.answer.split(" ")


@pytest.fixture
def client_with(monkeypatch):
    def make(answer: str) -> TestClient:
        svc = ChatService(FakeRetriever(), FakeLLM(answer))
        monkeypatch.setattr(main, "get_service", lambda: svc)
        return TestClient(main.app)

    return make


def test_chat_returns_only_cited_sources(client_with):
    c = client_with("1. 급보합니다 [2]")
    r = c.post("/chat", json={"question": "화재 시 조치?"})
    assert r.status_code == 200
    body = r.json()
    assert body["found"] is True
    assert [s["section_no"] for s in body["sources"]] == ["2.3.4.2"]
    assert body["sources"][0]["ref"] == 2  # 답변의 [2]와 같은 번호
    assert body["route"] == "manual" and body["session_id"]


def test_chat_not_found_has_no_sources(client_with):
    c = client_with(NOT_FOUND + " 설비명을 알려주세요.")
    body = c.post("/chat", json={"question": "LG 에어컨 CH05"}).json()
    assert body["found"] is False and body["sources"] == []
    assert body["route"] == "error_code"


def test_session_history_is_kept(client_with):
    c = client_with("답 [1]")
    sid = c.post("/chat", json={"question": "첫 질문"}).json()["session_id"]
    c.post("/chat", json={"question": "두번째", "session_id": sid})
    svc = main.get_service()
    assert [m["content"] for m in svc.sessions.get(sid) if m["role"] == "user"] == ["첫 질문", "두번째"]


def test_stream_events(client_with):
    c = client_with("1. 급보 [1]")
    with c.stream("POST", "/chat/stream", json={"question": "화재"}) as r:
        text = "".join(r.iter_text())
    assert "event: meta" in text and "event: token" in text and "event: sources" in text


def test_validation(client_with):
    c = client_with("x")
    assert c.post("/chat", json={"question": ""}).status_code == 422


def test_index_serves_ui(client_with):
    c = client_with("x")
    r = c.get("/")
    assert r.status_code == 200 and "코레일챗" in r.text
    assert c.get("/static/app.js").status_code == 200


def test_meta_question_bypasses_rag(client_with):
    """메타 질문은 검색·LLM을 거치지 않고 고정 답변을 준다 (출처 없음)."""
    c = client_with("절대 이 답이 나오면 안 됨 [1]")
    body = c.post("/chat", json={"question": "너는 어떤 챗봇이야?"}).json()
    assert body["route"] == "meta"
    assert body["answer"] == META_ANSWER
    assert body["found"] is True
    assert body["sources"] == []  # 가짜 출처가 붙지 않는다


def test_meta_question_is_not_kept_in_history(client_with):
    """메타 질문은 세션 이력에 남지 않아 다음 질문의 검색어를 오염시키지 않는다."""
    c = client_with("답 [1]")
    sid = c.post("/chat", json={"question": "첫 질문"}).json()["session_id"]
    c.post("/chat", json={"question": "너 뭐야?", "session_id": sid})
    svc = main.get_service()
    assert [m["content"] for m in svc.sessions.get(sid) if m["role"] == "user"] == ["첫 질문"]


def test_meta_stream(client_with):
    c = client_with("절대 이 답이 나오면 안 됨 [1]")
    with c.stream("POST", "/chat/stream", json={"question": "뭘 물어볼 수 있어?"}) as r:
        text = "".join(r.iter_text())
    assert '"route": "meta"' in text
    assert "코레일챗" in text and '"sources": []' in text
