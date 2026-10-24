"""확장 기능(에러코드 즉답·경고·양식·피드백/감사·자료실·세션·훈련·인수인계) — 외부 서비스 없이 검증한다."""

import json

import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.config import get_settings
from app.generation import chat as chat_mod
from app.generation.chat import ChatService, SessionStore
from app.generation.prompts import NOT_FOUND
from app.retrieval.router import report_form, route
from app.schemas import Chunk, HandoverItem
from app.services import library, logs, media, training
from app.services.safety import WEAK_EVIDENCE, safety_warnings

ROW = Chunk(
    chunk_id="error_codes:PT101", doc_id="error_codes", source_file="synthetic/tables/error_codes.csv",
    doc_type="error_code", page_start=1, page_end=1, error_code="PT101", equipment="판토그래프",
    text="설비: 판토그래프\n제조사: 동방전기\n에러코드: PT101\n증상: 상승 불능\n원인: 공기압 부족\n조치: MR 압력 확인",
    meta={"severity": "중", "manual_ref": "M01 2.1", "maker": "동방전기", "row": 3},
)
SEC = Chunk(
    chunk_id="M01:2.1:0", doc_id="M01_고속차량", source_file="synthetic/manuals/M01_고속차량.md",
    page_start=2, page_end=2, section_no="2.1", section_title="판토그래프 상승 불능", text="1) 상승 스위치 확인",
    figure_refs=["synthetic/images/M01-03_구조도.png", "synthetic/tables/x.csv"], updated="2026-10-20",
)
CASE = Chunk(
    chunk_id="history:H1", doc_id="failure_history", source_file="synthetic/tables/failure_history.csv",
    doc_type="repair_report", page_start=1, page_end=1, text="PT101 상승 불능, 공기 배관 누설 수리",
    meta={"id": "H-001", "date": "2026-03-02", "result": "복구", "downtime_min": "35", "manual_ref": "M01 2.1", "row": 1},
)


class FakeBM25:
    chunks = [ROW, SEC]


class FakeRetriever:
    has_error_codes = True
    bm25 = FakeBM25()

    def retrieve(self, query, rt, top_k=None, mode="hybrid"):
        return [(SEC, 0.03)]

    def find_error_code(self, code):
        return ROW if code.replace("-", "").upper() == "PT101" else None

    def search_cases(self, query, k=3):
        return [(CASE, 1.0)]

    def glossary(self):
        return [{"term": "MR", "abbr": None, "definition": "주공기관", "manual_ref": "M01 4.1"}]


class FakeLLM:
    model = "fake"
    client = None  # 비전 모델 호출이 실패하게

    def __init__(self, answer="1. 확인 [1]"):
        self.answer = answer
        self.calls = 0

    def chat(self, messages, format=None):
        self.calls += 1
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def stream(self, messages):
        yield self.chat(messages)


@pytest.fixture
def tmp_data(monkeypatch, tmp_path):
    monkeypatch.setattr(logs, "audit_path", lambda: tmp_path / "audit.jsonl")
    monkeypatch.setattr(logs, "feedback_path", lambda: tmp_path / "feedback.jsonl")
    monkeypatch.setattr(get_settings(), "review_path", tmp_path / "review.json")
    from app.generation import report

    monkeypatch.setattr(report, "reports_dir", lambda: tmp_path / "reports")
    return tmp_path


@pytest.fixture
def client(monkeypatch, tmp_data):
    def make(answer="1. 확인 [1]"):
        svc = ChatService(FakeRetriever(), FakeLLM(answer))
        monkeypatch.setattr(main, "get_service", lambda: svc)
        return TestClient(main.app), svc

    return make


def test_error_code_fast_path_skips_llm(client):
    c, svc = client(RuntimeError("LLM을 부르면 안 됨"))
    body = c.post("/chat", json={"question": "PT101 떴어요"}).json()
    assert body["route"] == "error_code" and body["found"] is True
    assert svc.llm.calls == 0
    assert "**PT101**" in body["answer"] and "- 원인: 공기압 부족 [1]" in body["answer"] and "[2]" in body["answer"]
    assert [s["ref"] for s in body["sources"]] == [1, 2]
    row, sec = body["sources"]
    assert row["doc_type"] == "error_code" and row["url"].endswith("#r-3")
    assert sec["url"].endswith("#s-2.1") and sec["updated"] == "2026-10-20"
    assert sec["figures"] == ["/files/synthetic/images/M01-03_%EA%B5%AC%EC%A1%B0%EB%8F%84.png"]  # 이미지만
    assert body["cases"][0]["id"] == "H-001" and body["cases"][0]["downtime_min"] == 35


def test_unknown_error_code_searches_manuals(client):
    c, svc = client("1. 확인 [1]")
    rt = route("ZZ999 에러", has_error_code_docs=True)
    assert rt.conditions == {"doc_type": "error_code"}
    # 코드만 물었으면 정해진 답(찾을 수 없음), 설비·증상도 말했으면 매뉴얼 전체에서 찾는다
    _, rt, hits, _ = svc.prepare("ZZ999 에러", None, None, None)
    assert rt.answer.startswith(NOT_FOUND) and "ZZ999" in rt.answer and hits == []
    _, rt, hits, _ = svc.prepare("ZZ999 떴는데 판토가 안 올라가", None, None, None)
    assert rt.answer is None and "doc_type" not in rt.conditions and hits


def test_stream_payload_has_warnings_and_cases(client):
    c, _ = client("1. 전차선 단전 확인 [1]")
    with c.stream("POST", "/chat/stream", json={"question": "전차선 단선 시 조치"}) as r:
        text = "".join(r.iter_text())
    payload = json.loads(text.split("event: sources")[1].split("data: ", 1)[1].splitlines()[0])
    assert any("검전" in w for w in payload["warnings"]) and payload["cases"]


def test_warnings():
    assert any("전차선 접근 금지" in w for w in safety_warnings("전차선 단선 조치"))
    assert any("열차감시원" in w for w in safety_warnings("선로 출입 전 확인할 것"))
    assert any("2인" in w for w in safety_warnings("승강기에 사람이 갇혔어요"))
    assert safety_warnings("출입문이 안 닫혀요") == []


def test_not_found_adds_weak_evidence_warning(client):
    c, _ = client(NOT_FOUND)
    body = c.post("/chat", json={"question": "출입문이 안 닫혀요"}).json()
    assert body["warnings"] == [WEAK_EVIDENCE]
    # 메타 질문에는 경고·사례가 붙지 않는다
    body = c.post("/chat", json={"question": "안녕"}).json()
    assert body["warnings"] == [] and body["cases"] == []


def test_photo_without_vlm_warns_and_continues(client):
    c, _ = client()
    body = c.post("/chat", json={"question": "출입문 고장", "image": "data:image/png;base64,AAAA"}).json()
    assert media.PHOTO_FAIL in body["warnings"] and body["found"] is True


@pytest.mark.parametrize(
    "q, form",
    [
        ("승강장 끼임 사고 경위서 작성해줘", "F02"),
        ("오늘 일일점검 결과 점검일지 만들어줘", "F03"),
        ("분기기 선로 작업계획서 작성해줘", "F04"),
        ("인수인계서 만들어줘", "F05"),
        ("열차 화재 보고서 작성해줘", "F01"),
    ],
)
def test_report_form_detection(q, form):
    assert report_form(q) == form
    rt = route(q)
    assert rt.kind == "report" and rt.form == form


def test_form_override_and_template(client):
    from app.generation.report import TEMPLATE, template_for

    c, svc = client("# 끼임 사고 경위\n## 1. 사고 경위\n- 10:00경 끼임")
    _, rt, _, messages = svc.prepare("승강장 끼임 사고 보고서 작성해줘", None, None, None, form="F02")
    assert rt.form == "F02" and "육하원칙" in messages[0]["content"]
    assert template_for("F02").name.startswith("F02_")
    assert template_for("F09") == TEMPLATE  # 없는 양식이면 기본 양식
    body = c.post("/chat", json={"question": "승강장 끼임 사고 보고서 작성해줘", "form": "F02"}).json()
    md = c.get(f"/reports/{body['file']['id']}/md").text
    assert "사고 경위서" in md and "## 2. 매뉴얼상 조치 기준" not in md and "매뉴얼상 조치 기준" in md


def test_feedback_audit_stats(client, tmp_data):
    c, _ = client(NOT_FOUND)
    c.post("/chat", json={"question": "출입문 고장", "user": "12345"})
    c.post("/chat", json={"question": "출입문 고장"})
    assert c.post("/feedback", json={"question": "q", "answer": "a", "rating": -1, "comment": "틀림"}).json() == {"ok": True}
    assert c.post("/feedback", json={"question": "q", "answer": "a", "rating": 2}).status_code == 422
    audit = logs.read(tmp_data / "audit.jsonl")
    assert audit[0]["user"] == "12345" and audit[0]["found"] is False and "elapsed_ms" in audit[0]
    st = c.get("/admin/stats").json()
    assert st["total"] == 2 and st["by_route"] == {"manual": 2}
    assert st["top_questions"][0] == {"q": "출입문 고장", "n": 2} and len(st["not_found"]) == 2
    assert st["feedback"]["down"] == 1 and st["feedback"]["recent"][0]["comment"] == "틀림"


def test_library_review_and_path_validation(client, tmp_data):
    c, _ = client()
    path = "synthetic/forms/F01_장애보고서.md"
    for bad in ("../pyproject.toml", "C:/Windows/win.ini", "synthetic/없는파일.md"):
        assert c.post("/library/review", json={"path": bad, "status": "ok"}).status_code == 404
        assert c.get("/library/review", params={"path": bad}).status_code == 404
    assert c.post("/library/review", json={"path": path, "status": "wrong", "note": "번호 틀림", "user": "kim"}).status_code == 200
    c.post("/library/review", json={"path": path, "section": "2.1", "status": "ok"})
    rv = c.get("/library/review", params={"path": path}).json()
    assert rv[""]["status"] == "wrong" and rv[""]["user"] == "kim" and rv["2.1"]["status"] == "ok"
    tree = {i["path"]: i for i in c.get("/library/tree").json()}
    assert tree[path]["kind"] == "form" and tree[path]["review"]["note"] == "번호 틀림"
    assert tree["비상시조치.pdf"]["kind"] == "pdf"


def test_sqlite_sessions_persist_trim_and_evict(tmp_path, monkeypatch):
    db = tmp_path / "s.db"
    s = SessionStore(db)
    for i in range(chat_mod.MAX_TURNS + 2):
        s.append("a", f"q{i}", f"a{i}")
    assert SessionStore(db).get("a")[0] == {"role": "user", "content": "q2"}  # 재시작 후에도 남고 최근 4턴만
    assert len(SessionStore(db).get("a")) == chat_mod.MAX_TURNS * 2
    monkeypatch.setattr(chat_mod, "MAX_SESSIONS", 2)
    m = SessionStore()
    for sid in ("x", "y", "x", "z"):  # x를 다시 써서 y가 가장 오래됨
        m.append(sid, "q", "a")
    assert m.get("y") == [] and m.get("x") and m.get("z")


SCENARIO = {"id": "T1", "title": "판토 상승 불능", "difficulty": "하", "situation": "판토그래프가 안 올라감",
            "expected_steps": ["관제에 보고", "MR 압력 확인", "보조 공기압축기 기동"], "manual_ref": "M01 2.1"}


def test_training_grade_llm_and_fallback():
    # LLM은 단계별로 답안의 해당 부분만 옮겨 적고 점수는 코드가 낸다. 답안에 없는 인용(2단계)은 버린다
    answer = "관제에 보고했습니다. 그리고 보조 공기압축기를 기동했습니다."
    quotes = {"steps": [{"step": "관제에 보고", "quote": "관제에 보고했습니다"},
                        {"step": "MR 압력 확인", "quote": "MR 압력을 확인"},
                        {"step": "보조 공기압축기 기동", "quote": "보조 공기압축기를 기동했습니다"}]}
    r = training.grade(FakeLLM(json.dumps(quotes)), SCENARIO, answer)
    assert r.score == 67 and r.matched == ["관제에 보고", "보조 공기압축기 기동"] and r.missed == ["MR 압력 확인"]
    r = training.grade(FakeLLM(RuntimeError("no ollama")), SCENARIO, "먼저 관제에 보고하고 MR 압력을 확인합니다")
    assert r.matched == ["관제에 보고", "MR 압력 확인"] and r.score == 67 and "자동 채점" in r.feedback


def test_training_endpoints(client, monkeypatch):
    c, _ = client(RuntimeError("no ollama"))
    monkeypatch.setattr(training, "load_scenarios", lambda: [SCENARIO])
    assert c.get("/training/scenarios").json()[0] == {k: SCENARIO[k] for k in ("id", "title", "difficulty", "situation", "manual_ref")}
    assert c.post("/training/grade", json={"id": "T1", "answer": "관제에 보고"}).json()["matched"] == ["관제에 보고"]
    assert c.post("/training/grade", json={"id": "없음", "answer": "x"}).status_code == 404


def test_handover_uses_f05(client):
    c, _ = client("## 1. 인계 사항\n- 3번선 선로전환기 전환 불능 조치 중임\n## 2. 진행 중 조치\n- 없음\n## 3. 주의 사항\n- 없음")
    body = c.post("/handover", json={"items": [{"question": "선로전환기 전환 불능", "answer": "1. 수동 전환 [1]"}],
                                     "from_user": "김", "to_user": "이"}).json()
    md = c.get(f"/reports/{body['file']['id']}/md").text
    # 인계자·인수자는 양식 표 칸에 들어간다 (본문이 아니라)
    assert "교대 인수인계서" in md and "| 인계자 | 김 |" in md and "| 인수자 | 이 |" in md and "3번선 선로전환기" in md


def test_handover_fallback_without_llm():
    from app.generation.report import handover_body

    md = handover_body(FakeLLM(RuntimeError("x")), [HandoverItem(question="PSD 고장", answer="a")], None, None, "야간 점검")
    assert "- PSD 고장" in md and "- 야간 점검" in md


def test_glossary(client):
    c, _ = client()
    assert c.get("/glossary").json()[0]["term"] == "MR"


def test_manual_url():
    assert library.manual_url("M02 1.3").startswith("/library?f=synthetic/manuals/M02_")
    assert library.manual_url("M02 1.3").endswith("#s-1.3") and library.manual_url("M99 1.1") == ""


def test_case_related_keeps_same_section_or_code_only():
    from app.generation.chat import case_related
    from app.schemas import Case, Chunk

    hit = Chunk(chunk_id="M03:2.1.4:0", doc_id="M03_신호설비", source_file="x.md", page_start=2, page_end=2,
                section_no="2.1.4", text="조치")
    same = Case(id="H1", summary="s", manual_ref="M03 2.1")
    other = Case(id="H2", summary="s", manual_ref="M05 2.1")
    coded = Case(id="H3", summary="s", manual_ref="M01 2.1", error_code="PT-102")
    assert case_related(same, "선로전환기 전환 불능", [(hit, 1.0)])
    assert not case_related(other, "선로전환기 전환 불능", [(hit, 1.0)])
    assert case_related(coded, "PT102 떴어", [])
