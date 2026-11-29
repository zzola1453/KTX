import json

import pytest

from app.agent import estimate_agent as ea
from app.services import estimate as e
from tests.test_estimate import standards, write


class ScriptedLLM:
    """도구 선택(format 있음)은 actions를 차례로, 최종 설명(format 없음)은 final을 돌려준다."""

    model = "fake"

    def __init__(self, actions, final=""):
        self.actions = list(actions)
        self.final = final
        self.calls = 0
        self.inputs = []

    def chat(self, messages, format=None):
        self.calls += 1
        self.inputs.append({"messages": [dict(m) for m in messages], "format": format})
        if format is None:
            return self.final
        return json.dumps(self.actions.pop(0)) if self.actions else json.dumps({"tool": "finish"})


@pytest.fixture
def review(tmp_path, monkeypatch):
    stds, info = standards(tmp_path)
    monkeypatch.setattr(e, "estimates_dir", lambda: tmp_path / "est")
    monkeypatch.setattr(e, "load_standards", lambda year=None, root=None, **kw: (stds, info))
    q = write(tmp_path / "q.csv", "품명,규격,단위,수량,단가,금액\n"
              "레일 교환,50kgN,m,10,150000,1500000\n"      # #1 과다 (+14.6%)
              "레일 교환 공사,50kgN,식,1,,2600000\n"        # #2 물량 확인 필요
              "레일 교환,50kgN,m,20,131000,2620000\n"       # #3 적정
              "현장 정리,,식,1,,500000\n")                  # #4 매칭 실패
    return e.review(q, "가나건설", 0.10)


def run(agent, res):
    return list(agent.run(res))


def test_agent_runs_chosen_tools_and_fills_missing_minimum(review):
    llm = ScriptedLLM([{"tool": "breakdown", "item": 1}, {"tool": "breakdown", "item": 1}, {"tool": "vendor_history", "item": 1}],
                      final="- #1 레일 교환: 품셈 대비 +14.6% 높음 → 산출 근거 요청")
    evs = run(ea.EstimateAgent(llm), review)
    steps = [ev for ev in evs if ev["type"] == "step"]
    chosen = [(s["tool"], s["item"], s["auto"]) for s in steps]
    # LLM이 고른 것 + 중복(breakdown #1 두 번째)은 실행하지 않음 + 빠진 최소 조사는 자동
    assert chosen[:2] == [("breakdown", 1, False), ("vendor_history", 1, False)]
    assert ("breakdown", 2, True) in chosen and ("alternatives", 4, True) in chosen
    assert ("breakdown", 3, True) not in chosen  # 적정 항목은 조사하지 않는다
    final = evs[-1]
    assert final["type"] == "final"
    assert final["analysis"][0].startswith("- #1 레일 교환: 품셈 대비 +14.6%")
    # #2·#4는 LLM 설명이 없어 코드 문장으로 채움, 물량·작업 내용은 업체 질문으로
    assert [ln[:4] for ln in final["analysis"]] == ["- #1", "- #2", "- #4"]
    assert any(q.startswith("#2 ") for q in final["questions"]) and any(q.startswith("#4 ") for q in final["questions"])


@pytest.mark.parametrize(
    ("invalid_action", "correction"),
    [
        ({"tool": "breakdown"}, "item 번호"),
        ({"tool": "search_manual", "query": "  "}, "query"),
    ],
)
def test_invalid_tool_arguments_are_corrected_then_auto_filled(review, invalid_action, correction):
    llm = ScriptedLLM([invalid_action, {"tool": "finish"}])
    events = run(ea.EstimateAgent(llm), review)
    steps = [event for event in events if event["type"] == "step"]
    correction_message = llm.inputs[1]["messages"][-1]["content"]

    assert correction in correction_message
    if correction == "item 번호":
        assert "#1, #2, #4" in correction_message
    assert not any("item(항목 번호)이 필요함" in event["observation"] for event in steps)
    assert any(step["tool"] == "breakdown" and step["item"] == 1 and step["auto"] for step in steps)
    assert any(step["tool"] == "alternatives" and step["item"] == 4 and step["auto"] for step in steps)
    schema = llm.inputs[0]["format"]
    assert any(
        "breakdown" in branch["properties"]["tool"]["enum"] and "item" in branch["required"]
        for branch in schema["anyOf"]
    )
    assert any(
        "search_manual" in branch["properties"]["tool"]["enum"] and "query" in branch["required"]
        for branch in schema["anyOf"]
    )


@pytest.mark.parametrize(
    ("number", "message"),
    [(99, "유효한 item 번호"), (3, "조사 대상"), (True, "유효한 item 번호")],
)
def test_action_validation_rejects_invalid_item_numbers(number, message):
    error = ea.action_error({"tool": "breakdown", "item": number}, 4, [0, 1, 3])
    assert error is not None and message in error


def test_breakdown_numbers_come_from_code(review):
    agent = ea.EstimateAgent(ScriptedLLM([]))
    list(agent.run(review))
    obs = agent._breakdown(0)
    assert "업체 단위 단가 150,000원/m" in obs and "+14.6%" in obs
    assert "품셈 단위당: 재료비 100,000원 · 노무비 30,000원" in obs
    assert "노무비의 64%" in obs  # (150,000 - 130,900) / 30,000


def test_line_with_number_not_in_observations_is_dropped(review):
    llm = ScriptedLLM([], final="- #1 레일 교환: 노임을 42% 높게 잡음 → 산출 근거 요청\n- #2 레일 교환 공사: 확인 필요")
    final = run(ea.EstimateAgent(llm), review)[-1]
    assert final["dropped"] == ["- #1 레일 교환: 노임을 42% 높게 잡음 → 산출 근거 요청"]
    assert final["analysis"][0].endswith("(자동)")  # 버린 줄은 코드 문장으로 대체
    assert "- #2 레일 교환 공사: 확인 필요" in final["analysis"]


def test_broken_llm_output_still_finishes(review):
    class Broken:
        model = "broken"

        def chat(self, messages, format=None):
            raise RuntimeError("ollama down")

    final = run(ea.EstimateAgent(Broken()), review)[-1]
    assert final["type"] == "final" and len(final["analysis"]) == 3
    assert all(ln.endswith("(자동)") for ln in final["analysis"])


def test_result_saved_and_goes_into_report(review):
    run(ea.EstimateAgent(ScriptedLLM([], final="- #1 레일 교환: 품셈 대비 +14.6% → 근거 요청")), review)
    saved = e.load_review(review["id"])
    md = e.report_markdown(saved)
    assert "항목별 원인 분석 (AI 보조 분석, 담당자 검토 필요)" in md
    assert "업체 확인 요청 사항" in md
    assert md.index("항목별 원인 분석") < md.index("종합 의견")


def test_vendor_history_excludes_current_review(review, tmp_path):
    agent = ea.EstimateAgent(ScriptedLLM([]))
    list(agent.run(review))
    assert "과거 견적 이력 없음" in agent._vendor_history(0)  # 방금 검토한 자신은 이력이 아니다


def test_all_ok_skips_llm(tmp_path, monkeypatch):
    stds, info = standards(tmp_path)
    monkeypatch.setattr(e, "estimates_dir", lambda: tmp_path / "est")
    monkeypatch.setattr(e, "load_standards", lambda year=None, root=None, **kw: (stds, info))
    res = e.review(write(tmp_path / "ok.csv", "품명,규격,단위,수량,금액\n레일 교환,50kgN,m,10,1309000\n"), "가나", 0.10)
    llm = ScriptedLLM([])
    final = run(ea.EstimateAgent(llm), res)[-1]
    assert llm.calls == 0 and final["analysis"] == [] and "적정" in final["note"]


def test_line_with_japanese_or_placeholder_is_dropped(review):
    llm = ScriptedLLM([], final="- #1 ケーブル: 품셈 대비 +14.6% 과다\n- #2 레일 교환 공사: 품셈 노무비의 N%")
    final = run(ea.EstimateAgent(llm), review)[-1]
    assert len(final["dropped"]) == 2 and all(ln.endswith("(자동)") for ln in final["analysis"])


def test_agent_endpoint_streams_steps_then_final(review, monkeypatch):
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    import app.main as main

    llm = ScriptedLLM([{"tool": "breakdown", "item": 1}], final="- #1 레일 교환: 품셈 대비 +14.6% 과다 → 근거 요청")
    monkeypatch.setattr(main, "get_service", lambda: SimpleNamespace(llm=llm, retriever=None))
    with TestClient(main.app) as c:
        body = c.post(f"/estimate/review/{review['id']}/agent").text
        assert c.post("/estimate/review/" + "0" * 32 + "/agent").status_code == 404
    events = [ln[7:] for ln in body.splitlines() if ln.startswith("event: ")]
    assert events[0] == "step" and events[-1] == "final" and "error" not in events


def test_auto_endpoint_review_agent_report_in_one_upload(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    import app.main as main
    from app.generation import report

    stds, info = standards(tmp_path)
    monkeypatch.setattr(e, "estimates_dir", lambda: tmp_path / "est")
    catalogs = []

    def load_selected_standards(year=None, root=None, diesel=None, catalog="rail"):
        catalogs.append(catalog)
        return stds, {**info, "catalog": catalog, "catalog_label": e.STANDARD_CATALOGS[catalog]["label"],
                      "synthetic": catalog == "building"}

    monkeypatch.setattr(e, "load_standards", load_selected_standards)
    monkeypatch.setattr(report, "reports_dir", lambda: tmp_path / "reports")
    llm = ScriptedLLM([{"tool": "breakdown", "item": 1}], final="- #1 레일 교환: 품셈 대비 +14.6% 과다 → 근거 요청")
    monkeypatch.setattr(main, "get_service", lambda: SimpleNamespace(llm=llm, retriever=None))
    quote = "품명,규격,단위,수량,단가,금액\n레일 교환,50kgN,m,10,150000,1500000\n".encode("utf-8-sig")
    with TestClient(main.app) as c:
        body = c.post("/estimate/auto", data={"vendor": "가나건설", "tolerance": "10", "catalog": "building"},
                      files={"file": ("q.csv", quote, "text/csv")}).text
        events = [ln[7:] for ln in body.splitlines() if ln.startswith("event: ")]
        assert events[0] == "review" and events[-1] == "report" and "final" in events and "error" not in events
        rid = json.loads([ln[6:] for ln in body.splitlines() if ln.startswith("data: ")][-1])["id"]
        md = c.get(f"/reports/{rid}/md").text
    assert catalogs == ["building", "building"]
    assert "검토 기준: 건축" in md and "가상 기준 자료" in md
    assert "항목별 원인 분석" in md and "+14.6%" in md  # 에이전트 결과가 보고서에 들어감


def test_auto_endpoint_reports_bad_quote_as_error_event(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    import app.main as main

    stds, info = standards(tmp_path)
    monkeypatch.setattr(e, "load_standards", lambda year=None, root=None, **kw: (stds, info))
    monkeypatch.setattr(main, "get_service", lambda: SimpleNamespace(llm=ScriptedLLM([]), retriever=None))
    with TestClient(main.app) as c:
        body = c.post("/estimate/auto", files={"file": ("q.csv", "아무,표\n1,2\n".encode(), "text/csv")}).text
    assert "event: error" in body and "머리글" in body
