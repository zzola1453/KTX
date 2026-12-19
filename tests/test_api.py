"""외부 서비스 없이 API 계약만 검증한다 (Retriever·LLM을 가짜로 대체)."""

import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.generation import chat as chat_mod
from app.generation.chat import ChatService, SessionStore
from app.generation.prompts import CLARIFY_ANSWER, GREETING_ANSWER, META_ANSWER, NOT_FOUND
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


@pytest.fixture(autouse=True)
def tmp_logs(monkeypatch, tmp_path):
    """감사 로그·피드백을 실제 Data/using 대신 임시 폴더에 쓴다."""
    from app.services import logs

    monkeypatch.setattr(logs, "audit_path", lambda: tmp_path / "audit.jsonl")
    monkeypatch.setattr(logs, "feedback_path", lambda: tmp_path / "feedback.jsonl")
    return tmp_path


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


@pytest.mark.parametrize(
    "answer, refs",
    [
        ("1. 정차 [1-1]", [1]),        # qwen2.5:7b가 자주 쓰는 형식
        ("1. 정차 [1-2]", [1, 2]),
        ("1. 정차 [1, 3]", [1, 3]),
        ("1. 정차 [2][3]", [2, 3]),
    ],
)
def test_citation_formats(client_with, answer, refs):
    body = client_with(answer).post("/chat", json={"question": "화재 시 조치?"}).json()
    assert [s["ref"] for s in body["sources"]] == refs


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


def test_greeting_gets_short_answer(client_with):
    c = client_with("절대 이 답이 나오면 안 됨 [1]")
    body = c.post("/chat", json={"question": "안녕하세요!"}).json()
    assert body["answer"] == GREETING_ANSWER and body["sources"] == []


@pytest.mark.parametrize(
    "q, expect_prev",
    [
        ("그럼 서울교통공사는?", True),          # 앞 질문을 이어받음
        ("그럼 승강장이면?", True),              # 설비 어휘가 있어도 '그럼'으로 시작
        ("승강장 안전문이 고장나면?", False),    # 새 주제 — 직전 질문(터널 화재)을 붙이면 검색이 오염됨
    ],
)
def test_search_query_prepends_previous_only_for_followups(q, expect_prev):
    svc = ChatService(FakeRetriever(), FakeLLM("x"))
    history = [{"role": "user", "content": "터널 화재 조치"}, {"role": "assistant", "content": "답"}]
    assert svc._search_query(q, history).startswith("터널 화재 조치") is expect_prev


def test_ingest_is_blocked_from_other_hosts(client_with):
    assert client_with("x").post("/ingest").status_code == 403  # TestClient 주소는 'testclient'


@pytest.mark.parametrize("header", ["X-Forwarded-For", "Tailscale-User-Login", "CF-Connecting-IP"])
def test_ingest_is_blocked_through_local_proxy(client_with, header):
    # tailscale serve·터널은 같은 PC에서 전달해 주소가 127.0.0.1로 보인다
    client_with("x")
    local = TestClient(main.app, client=("127.0.0.1", 50000))
    assert local.post("/ingest", headers={header: "someone"}).status_code == 403


def test_session_store_evicts_oldest(monkeypatch):
    monkeypatch.setattr(chat_mod, "MAX_SESSIONS", 2)
    s = SessionStore()
    for sid in ("a", "b", "c"):
        s.append(sid, "q", "a")
    assert s.get("a") == [] and s.get("c")


def test_followup_prompt_names_previous_question():
    svc = ChatService(FakeRetriever(), FakeLLM("x"))
    svc.sessions.append("s", "스크린도어 고장 시 코레일 절차는?", "답")
    _, _, _, messages = svc.prepare("그럼 서울교통공사는?", "s", None, None)
    assert "앞 질문: 스크린도어 고장 시 코레일 절차는?" in messages[-1]["content"]


def test_vague_question_asks_back_then_joins_answer(client_with):
    """무엇이 고장났는지 없는 질문은 되묻고, 다음 답을 원래 질문과 이어 검색한다."""
    c = client_with("절대 이 답이 나오면 안 됨 [1]")
    body = c.post("/chat", json={"question": "설비가 고장났을 때 어떻게 대처해?"}).json()
    assert body["route"] == "clarify" and body["answer"] == CLARIFY_ANSWER and body["sources"] == []
    assert body["found"] is True  # '찾을 수 없음' 박스로 보이지 않는다
    svc = main.get_service()
    _, _, _, messages = svc.prepare("승강장 안전문", body["session_id"], None, None)
    assert "앞 질문: 설비가 고장났을 때 어떻게 대처해?" in messages[-1]["content"]


def test_report_request_creates_word_file(client_with, monkeypatch, tmp_path):
    import io

    from docx import Document

    from app.generation import report

    monkeypatch.setattr(report, "reports_dir", lambda: tmp_path)
    # 사용자가 말하지 않은 장소·조치는 ground_report가 "확인 필요"로 바꾼다
    c = client_with("# 열차 화재 조치 보고서\n## 1. 발생 개요\n- 장소: 서울역\n- 내용: 열차 화재 발생\n## 2. 조치 현황\n- **관제사**에게 급보함")
    body = c.post("/chat", json={"question": "열차 화재 조치 보고서 작성해줘"}).json()
    assert body["route"] == "report" and body["file"]["title"] == "열차 화재 조치 보고서"

    r = c.get(f"/reports/{body['file']['id']}/docx")
    assert r.status_code == 200 and ".docx" in r.headers["content-disposition"]
    paras = [p.text for p in Document(io.BytesIO(r.content)).paragraphs]
    assert not any("서울역" in p or "관제사에게" in p for p in paras), paras
    assert any("열차 화재 발생" in p for p in paras) and any(p.startswith("[2] 2.3.4.2 화재") for p in paras)
    # '3. 매뉴얼상 조치 기준'은 모델 요약이 아니라 근거 원문 그대로
    assert "3. 매뉴얼상 조치 기준" in paras and "본문 1" in paras and "본문 3" in paras

    assert c.get("/reports/../../etc/docx").status_code == 404
    assert c.get("/reports/" + "0" * 32 + "/docx").status_code == 404


def test_report_not_found_or_no_topic_makes_no_file(client_with):
    c = client_with(NOT_FOUND)
    assert c.post("/chat", json={"question": "열차 화재 보고서 써줘"}).json()["file"] is None
    # 대화 이력도 주제도 없으면 무엇에 대한 보고서인지 되묻는다
    body = c.post("/chat", json={"question": "보고서 작성해줘"}).json()
    assert body["route"] == "clarify" and body["file"] is None


def test_report_keeps_only_listed_citations():
    from app.generation.report import report_body
    from app.schemas import Source

    src = Source(ref=1, chunk_id="x", source_file="a.pdf", section_no="2.3", section_title="화재", section_path="",
                 page_start=5, page_end=5, page_label=None, org="공통", score=0, snippet="")
    md = report_body("# 제목\n1. 급보 [1-1]\n2. 대피 [2-3]\n※ 모델이 붙인 주의", [src])
    assert md.startswith("1. 급보 [1]") and "[2" not in md.split("## 참고 근거")[0] and "모델이 붙인" not in md


def test_report_fills_korail_template(tmp_path, monkeypatch):
    from datetime import datetime

    from app.generation import report

    monkeypatch.setattr(report, "reports_dir", lambda: tmp_path)
    f = report.save_report("# 사상 사고 발생 보고\n## 1. 발생 개요\n- 일시: 오늘 16:00경", [], now=datetime(2026, 10, 14, 17, 5))
    md = next(tmp_path.glob("*/*.md")).read_text(encoding="utf-8")
    assert f["title"] == "사상 사고 발생 보고" and "{{" not in md
    assert "| 결재 | 담당 | 팀장 | 사업소장 |" in md       # F01 장애보고서 양식의 결재란
    assert "| 보고일시 | 2026. 10. 14.(수) 17:05 |" in md     # 날짜는 모델이 아니라 서버가 채움
    assert "# 사상 사고 발생 보고" in md and "## 1. 발생 개요" in md and "- 일시: 오늘 16:00경" in md


def test_commit_falls_back_to_version_file(monkeypatch):
    """오프라인 설치(scripts/offline)에는 git이 없어 VERSION 파일의 커밋을 /health에 낸다."""
    from pathlib import Path

    def no_git(*a, **k):
        raise OSError("git 없음")

    orig = Path.read_text
    monkeypatch.setattr(main.subprocess, "run", no_git)
    monkeypatch.setattr(Path, "read_text", lambda self, *a, **k: "abcdef0123456789\n" if self.name == "VERSION" else orig(self, *a, **k))
    assert main._commit() == "abcdef0"
