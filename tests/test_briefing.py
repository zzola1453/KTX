"""아침 안전교육 브리핑. 코레일 실자료 없이 테스트 안에서 만든 작은 hwpx와 가짜 LLM으로 돈다."""

import json
import zipfile

import pytest

from app.briefing.plan_reader import merge_pages, page_to_partial
from app.briefing.review import build_briefing, ppe_from, tools_from
from app.briefing.risk_table import RiskCard, RiskItem, parse_codes, parse_risk_hwpx, split_hazard_info
from app.schemas import WorkPlan

NS = 'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph"'


@pytest.fixture(autouse=True)
def no_real_cases(monkeypatch):
    """git에 든 실제 사고사례 파일(Data/public)에 테스트 결과가 좌우되지 않게 기본은 사례 없음."""
    from app.briefing import cases

    monkeypatch.setattr(cases, "load_cases", lambda: ())


def _cell(col, row, *lines):
    paras = "".join(f"<hp:p><hp:run><hp:t>{t}</hp:t></hp:run></hp:p>" for t in lines)
    return f'<hp:tc><hp:subList>{paras}</hp:subList><hp:cellAddr colAddr="{col}" rowAddr="{row}"/></hp:tc>'


def _table(name, code, content, items):
    cells = [_cell(0, 0, "작업(공정)명"), _cell(1, 0, name, code), _cell(0, 2, "작업내용"), _cell(1, 2, content)]
    for r, (hazard, measures) in enumerate(items, start=5):
        cells += [_cell(0, r, hazard), _cell(2, r, *measures)]
    return f"<hp:tbl><hp:tr>{''.join(cells)}</hp:tr></hp:tbl>"


@pytest.fixture
def hwpx(tmp_path):
    p = tmp_path / "risk.hwpx"
    sec0 = f"<hs:sec {NS} xmlns:hs='x'>" + _table("바닥작업", "건축-1", "바닥작업", [
        ("장판지 절단 중 칼에 손가락 부상(베임)", ["- 안전보호구(베임방지장갑,", "보안경, 마스크) 착용 철저", "- 안전수칙준수"]),
    ]) + _table("고소장비-사다리작업", "공통-5", "사다리 작업", [
        ("사다리 상단부 사용으로 넘어짐(떨어짐)", ["2인1조 작업", "안전모 착용"]),
    ]) + "</hs:sec>"
    sec1 = f"<hs:sec {NS} xmlns:hs='x'>" + _table("바닥작업", "건축-1", "바닥작업", [
        ("바닥 철거 시 파편에 의한 사고(부딪힘)", ["- 보안경 착용"]),
    ]) + "</hs:sec>"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("Contents/section0.xml", sec0)
        z.writestr("Contents/section1.xml", sec1)
    return p


def test_parse_codes():
    assert parse_codes("위험성 평가 : 공통-1,2,3 사무-1,3 건축-1,3") == ["공통-1", "공통-2", "공통-3", "사무-1", "사무-3", "건축-1", "건축-3"]
    # OCR이 쉼표를 마침표로 읽어도, 중복은 한 번만
    assert parse_codes("설비-1.3.10,14  공통-1, 공통-1") == ["설비-1", "설비-3", "설비-10", "설비-14", "공통-1"]
    assert parse_codes("") == []


def test_parse_risk_hwpx_merges_repeated_code(hwpx):
    t = parse_risk_hwpx(hwpx)
    assert set(t) == {"건축-1", "공통-5"}
    c = t["건축-1"]
    assert c.name == "바닥작업" and len(c.items) == 2  # 두 쪽에 걸친 표를 합침
    assert c.items[0].hazard == "장판지 절단 중 칼에 손가락 부상" and c.items[0].accident == "베임"
    # '-' 항목이 있는 칸은 '-' 없는 줄을 앞 항목에 잇는다
    assert c.items[0].measures == ["안전보호구(베임방지장갑, 보안경, 마스크) 착용 철저", "안전수칙준수"]
    # '-'가 없는 칸은 줄마다 한 항목
    assert t["공통-5"].items[0].measures == ["2인1조 작업", "안전모 착용"]


def test_split_hazard_info():
    paras = ["작업(공정)명", "코드번호", "바닥작업", "건축-1", "○ 작업표준, 작업절차에 관한 정보", "- 수공구 작업수칙(시설-52)",
             "작업(공정)명", "코드번호", "미장작업", "건축-2", "수공구(미장도구)"]
    info = split_hazard_info(paras)
    assert set(info) == {"건축-1", "건축-2"} and "시설-52" in info["건축-1"]


def test_tools_and_ppe():
    info = "수공구(스크래퍼, 헤라,망치,정)\n사다리 상태 확인 및 하부 미끄럼 방지부 확인\n공기구-드릴\n* 그라인더: Dewalt(DCG-405)\n○ 작업표준\n- 드릴 작업수칙"
    assert tools_from(info) == ["수공구(스크래퍼, 헤라,망치,정)", "그라인더: Dewalt(DCG-405)"]
    assert ppe_from(["베임방지장갑, 보안경 착용", "송기마스크 착용"]) == ["보안경", "송기마스크", "베임방지장갑"]


def test_continuation_page_ignores_invented_header():
    # 계속 쪽(첫 쪽 아님)에 모델이 앞 건 관리번호·작업명을 지어내 넣어도 새 건으로 나누지 않고 위험성평가만 받는다
    p1 = page_to_partial({"no": "B-02호", "tasks": ["화장실 수선"], "risk_text": ""})
    p2 = page_to_partial({"no": "A-01호", "tasks": ["철거작업"], "risk_text": "위험성 평가 : 설비-1,3\n작업안전수칙 : 설비원수칙, 정리정돈수칙"})
    plans = merge_pages([(1, p1, True), (2, p2, False)])
    assert len(plans) == 1 and plans[0].no == "B-02호" and plans[0].tasks == ["화장실 수선"]
    assert plans[0].risk_codes == ["설비-1", "설비-3"] and plans[0].rules == ["설비원수칙", "정리정돈수칙"]


def test_page_merge_by_management_no():
    p1 = page_to_partial({"no": "A-01호", "tasks": ["바닥 보수"], "steps": ["재료준비"], "risk_text": "", "hazards": []})
    p2 = page_to_partial({"no": "", "tasks": [], "hazards": [{"phase": "작업 중", "hazard": "넘어짐", "measure": "정리"}],
                          "risk_text": "위험성 평가 : 공통-1,2 건축-1"})
    p3 = page_to_partial({"no": "A-02호", "tasks": ["배관 수선"], "risk_text": "설비-1"})
    plans = merge_pages([(1, p1), (2, p2), (3, p3)])
    assert [p.no for p in plans] == ["A-01호", "A-02호"]
    assert plans[0].pages == [1, 2] and plans[0].risk_codes == ["공통-1", "공통-2", "건축-1"]
    assert plans[0].hazards[0].hazard == "넘어짐" and plans[1].risk_codes == ["설비-1"]


class FakeLLM:
    def __init__(self, review: dict | None, script: dict | None = None):
        self.review, self.script, self.calls = review, script, []

    def chat(self, messages, format=None):
        self.calls.append(messages)
        data = self.review if "checkpoints" in json.dumps(format) else self.script
        if data is None:
            raise RuntimeError("LLM 꺼짐")
        return json.dumps(data, ensure_ascii=False)


def _table_obj():
    return {
        "건축-1": RiskCard("건축-1", "바닥작업", "바닥작업", [RiskItem("장판지 절단 중 부상", "베임", ["베임방지장갑 착용"])]),
        "공통-1": RiskCard("공통-1", "작업장 내 이동(도보)", "이동", [RiskItem("미끄러짐", "넘어짐", ["바닥 확인"])]),
        "공통-5": RiskCard("공통-5", "고소장비-사다리작업", "사다리", [RiskItem("상단부 사용", "떨어짐", ["2인1조", "안전모 착용"])]),
    }


def _plan():
    return WorkPlan(site="부산역", tasks=["직원식당 바닥 보수"], risk_codes=["공통-1", "건축-1", "건축-1", "건축-99"])


def test_build_briefing_filters_llm_output():
    llm = FakeLLM(
        {"step_review": ["보양 단계 없음"], "safety_review": [], "suggest_codes": ["공통-5", "건축-1", "없는-1"],
         "checkpoints": [
             {"title": "베임 주의", "detail": "베임방지장갑 착용", "code": "건축-1", "task": "바닥"},
             {"title": "사다리 2인1조", "detail": "상단부 금지", "code": "공통-5"},
             {"title": "지어낸 근거", "detail": "x", "code": "건축-99"},
         ]},
        {"opening": "안녕하십니까.", "points": ["첫째 베임.", "둘째 사다리."], "closing": "안전하지 않으면 작업하지 않는다."},
    )
    r = build_briefing(llm, _plan(), _table_obj())
    assert r.plan.risk_codes == ["공통-1", "건축-1", "건축-99"]  # 중복 제거
    assert r.unknown_codes == ["건축-99"]
    assert [c.code for c in r.codes if c.suggested] == ["공통-5"]  # 이미 있는 코드·없는 코드는 권고에서 뺌
    assert [c.code for c in r.checkpoints] == ["건축-1", "공통-5"]  # 표에 없는 근거는 버림
    assert r.script_parts == ["안녕하십니까.", "첫째 베임.", "둘째 사다리.", "안전하지 않으면 작업하지 않는다."]
    assert "베임방지장갑" in r.ppe and "안전모" in r.ppe


def test_build_briefing_fail_open():
    r = build_briefing(FakeLLM(None, None), _plan(), _table_obj())
    # LLM이 실패해도 작업 코드(건축)를 앞에 둔 체크포인트와 기본 대본이 나온다
    assert r.checkpoints[0].code == "건축-1"
    assert len(r.script_parts) == len(r.checkpoints) + 2 and r.script_parts[1].startswith("1번째")


def test_slides_match_script(tmp_path, monkeypatch):
    from app.briefing import outputs

    llm = FakeLLM({"step_review": [], "safety_review": [], "suggest_codes": [], "checkpoints": [
        {"title": "베임 주의", "detail": "장갑", "code": "건축-1"}]}, {"opening": "인사", "points": ["하나"], "closing": "끝"})
    r = build_briefing(llm, _plan(), _table_obj())
    slides = outputs.slides_for(r)
    assert [s["say"] for s in slides if s["say"] in ("인사", "하나", "끝")] == ["인사", "하나", "끝"]  # 대본과 카드 순서 일치
    assert "장판지 절단 중 부상" in " ".join(slides[-2]["body"])  # 체크포인트 카드에 해당 코드 위험요인

    monkeypatch.setattr(outputs, "root", lambda: tmp_path)
    md = outputs.briefing_markdown(r)
    assert "## 5. 위험성평가 세부" in md and "건축-99" in md
    r.media = {}
    outputs.save_result(r)
    assert outputs.load_result(r.id).checkpoints[0].code == "건축-1"
    assert outputs.load_result("../etc") is None


def test_speakable_reads_numbers_and_symbols():
    from app.briefing.tts import speakable

    assert speakable("부산역(위생,배관) 2층, 2인 1조로 3명") == "부산역 이층, 이인 일조로 세 명"
    assert speakable("1번째, 전원 off 후 작업; MCC판넬 (공통-5)") == "첫째, 전원 오프 후 작업. 엠씨씨판넬"
    assert speakable("공통-11 기준 2m, 1 번출, 10시, 5번 반복") == "공통 십일번 기준 이미터, 일번출, 열 시, 다섯 번 반복"


def test_reattribute_fixes_wrong_code_only_when_clear():
    from app.briefing.review import reattribute
    from app.schemas import Checkpoint, CodeCard

    def card(code, name, content, hazard, measure):
        return CodeCard(code=code, name=name, content=content,
                        items=[{"hazard": hazard, "accident": "", "measures": [measure]}])

    cards = [
        card("설비-3", "위생설비 작업", "위생설비 교체", "세면대 운반 중 중량물에 의한 요통", "2인1조 운반"),
        card("공통-5", "고소장비-사다리작업", "사다리 작업", "사다리 상단부 사용으로 떨어짐", "2인1조, 최상단 사용 금지"),
        card("공통-11", "공기구-드릴", "공기구-드릴", "회전부 말림", "장갑 착용 금지"),
        card("공통-1", "작업장 내 이동(도보)", "작업장 내 이동", "바닥 물기로 넘어짐", "미끄럼 주의"),
    ]
    cps = [
        Checkpoint(title="사다리는 2인 1조, 최상단 작업 금지", detail="사다리 사용 시 두 사람이 함께", code="설비-3"),  # 틀림 → 공통-5
        Checkpoint(title="중량물 이동 시 2인 1조", detail="세면대 운반은 두 사람이", code="설비-3"),  # 본문에 중량물 → 유지
        Checkpoint(title="드릴 사용 시 장갑 금지", detail="회전부에 말려 들어갈 수 있다", code="공통-11"),  # '드릴'을 형태소 분석이 놓쳐도 유지
        Checkpoint(title="사무실 이동 시 동선 확보", detail="급하게 뛰지 않는다", code="공통-1"),  # 이름 일치 → 유지
    ]
    reattribute(cps, cards)
    assert [c.code for c in cps] == ["공통-5", "설비-3", "공통-11", "공통-1"]


def test_tts_engine_falls_back_to_sapi(monkeypatch, tmp_path):
    from app.briefing import tts
    from app.config import get_settings

    s = get_settings()
    monkeypatch.setattr(s, "tts_engine", "melo")
    monkeypatch.setattr(s, "tts_python", tmp_path / "없음" / "python.exe")
    assert tts.engine() == "sapi"  # 전용 환경이 없는 서버에서도 음성 자료는 나온다


def test_illust_choose_and_card_image(tmp_path, monkeypatch):
    pytest.importorskip("PIL")
    from PIL import Image

    from app.briefing import illust, video
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "using_dir", tmp_path / "using")
    monkeypatch.setattr(illust, "CHOSEN_DIR", tmp_path / "chosen")
    cand = illust.candidates_dir() / "공통-5"
    cand.mkdir(parents=True)
    Image.new("RGB", (1024, 1024), "#88aacc").save(cand / "1.png")

    assert illust.image_for("공통-5") is None
    assert illust.listing() == [{"code": "공통-5", "candidates": [1], "chosen": False}]
    assert illust.candidate_path("../../etc", 1) is None  # 경로 조작 방지
    out = illust.choose("공통-5", 1)
    assert out.suffix == ".jpg" and Image.open(out).size == (illust.JPG_SIZE, illust.JPG_SIZE)
    assert illust.image_for("공통-5") == str(out)

    png = video.card(tmp_path / "c.png", "체크포인트 1 · 공통-5", "사다리는 2인 1조", ["최상단 사용 금지"], image=out)
    img = Image.open(png)
    assert img.size == (video.W, video.H)
    assert img.getpixel((video.W - 40 - 10, video.H // 2))[:3] != (255, 255, 255)  # 오른쪽에 그림이 들어감
    illust.unchoose("공통-5")
    assert illust.image_for("공통-5") is None


def test_captions_split_and_srt(tmp_path):
    pytest.importorskip("PIL")
    from PIL import Image

    from app.briefing import video

    chunks = video.caption_chunks("첫째, 사다리는 2인 1조로 씁니다. 최상단에 서지 마세요!\n" + "안전대 고리를 걸고, " * 20 + "작업합니다.")
    assert chunks[:2] == ["첫째, 사다리는 2인 1조로 씁니다.", "최상단에 서지 마세요!"]
    assert len(chunks) > 3 and all(c for c in chunks)  # 긴 문장은 자막 띠 2줄 안으로 나뉜다
    assert "".join(chunks[2:]).replace(" ", "") == ("안전대 고리를 걸고, " * 20 + "작업합니다.").replace(" ", "")

    png = video.card(tmp_path / "c.png", "체크포인트 1", "사다리", ["최상단 금지"], caption=chunks[0])
    assert Image.open(png).getpixel((5, video.H - 5))[:3] == (0x11, 0x18, 0x27)  # 자막 띠

    srt = video.write_srt([(0.0, 1.5, "가"), (1.8, 62.25, "나")], tmp_path / "a.srt").read_text(encoding="utf-8")
    assert srt == "1\n00:00:00,000 --> 00:00:01,500\n가\n\n2\n00:00:01,800 --> 00:01:02,250\n나\n\n"


def test_records_kept_media_purged_and_history(tmp_path, monkeypatch):
    import os
    import time

    from app.briefing import outputs
    from app.config import get_settings

    monkeypatch.setattr(outputs, "root", lambda: tmp_path)
    s = get_settings()
    monkeypatch.setattr(s, "briefing_media_days", 7)
    monkeypatch.setattr(s, "briefing_keep_days", 1095)
    llm = FakeLLM({"step_review": ["보양 단계 없음 (건축-1 표준 공정순서)"], "safety_review": [], "suggest_codes": [], "checkpoints": [
        {"title": "베임 주의", "detail": "장갑", "code": "건축-1"}]}, {"opening": "인사", "points": ["하나"], "closing": "끝"})

    def made(days_ago: int, site: str):
        r = build_briefing(llm, _plan(), _table_obj())
        r.plan.site, r.author = site, "홍길동"
        r.created = time.strftime("%Y-%m-%dT%H:%M", time.localtime(time.time() - days_ago * 86400))
        r.media = {"docx": True, "status": "done"}
        outputs.save_result(r)
        for n in [*outputs.MEDIA_FILES, "브리핑.docx", "card00.png"]:
            (tmp_path / r.id / n).write_bytes(b"x")
        os.utime(tmp_path / r.id / "result.json")  # 음성 생성 뒤 다시 써진 것처럼 — 보관 기간은 created로 센다
        return r

    new, old, ancient = made(1, "부산역"), made(30, "부산진역"), made(1200, "구포역")
    outputs.purge()
    assert (tmp_path / new.id / "브리핑.mp4").exists()
    assert not (tmp_path / old.id / "브리핑.mp4").exists() and not (tmp_path / old.id / "card00.png").exists()
    assert (tmp_path / old.id / "브리핑.docx").exists()  # 교육 기록은 남김
    assert outputs.load_result(old.id).media["status"] == "expired"
    assert not (tmp_path / ancient.id).exists()

    rows = outputs.history()
    assert [r["site"] for r in rows] == ["부산역", "부산진역"] and rows[0]["author"] == "홍길동"
    assert [r["site"] for r in outputs.history("진역")] == ["부산진역"]

    md = outputs.briefing_markdown(new)
    assert "### AI 참고 의견" in md and outputs.OPINION_NOTE in md and "(작업순서) 보양 단계 없음 (건축-1 표준 공정순서)" in md


INFO = """공정(작업)순서
기계･기구 및 설비
안전작업계획서 작성
및 작업상 위험요인 협의
↓
○ 작업표준, 작업절차에 관한 정보
- 사다리 작업 안전수칙(공통-01)
○ 기계･기구 및 설비의 사양서, 물질안전보건자료 등의 유해･위험요인에 관한 정보
- 노루페인트 신나
- 공구 매뉴얼
○ 재해사례, 재해통계 등에 관한 정보
- 아차사고2건
○ 안전작업허가증 필요작업 유무(유■, 무□)
안전보호구 착용
↓
안전모, 안전화, 안전조끼
3
사다리 상태 확인
↓
사다리
2
↓
작업완료 보고 및
사용자 인수인계"""


def test_hazard_info_steps_permit_accidents_and_slides():
    from app.briefing import outputs
    from app.briefing.review import _opinions, accident_record, permit_needed, process_steps

    assert process_steps(INFO) == ["안전작업계획서 작성 및 작업상 위험요인 협의", "안전보호구 착용", "사다리 상태 확인",
                                   "작업완료 보고 및 사용자 인수인계"]
    assert permit_needed(INFO) and not permit_needed(INFO.replace("유■, 무□", "유□, 무■"))
    assert accident_record(INFO) == "아차사고 2건"

    table = _table_obj()
    table["공통-5"].hazard_info = INFO
    plan = _plan()
    plan.steps, plan.notes, plan.risk_codes = ["자재 반입", "사다리 설치", "바닥 보수"], "우천 시 작업 중지", ["건축-1", "공통-5"]
    llm = FakeLLM({"step_review": ["보양 단계 없음 (건축-1 표준 공정순서)"],
                   "safety_review": ["해당 작업의 위험성평가 코드 (공통-5) 가 계획서에 누락됨", "공통-5 작업에 전도방지대 설치가 없음"],
                   "suggest_codes": [], "checkpoints": [{"title": "사다리 2인 1조", "detail": "최상단 금지", "code": "공통-5"}]},
                  {"opening": "인사", "plan_steps": ["반입 설명", "사다리 설명", "보수 설명"], "points": ["하나"], "closing": "끝"})
    r = build_briefing(llm, plan, table)
    assert r.safety_review == ["공통-5 작업에 전도방지대 설치가 없음"]  # 있는 코드를 '누락'이라 한 의견만 버림
    assert r.script_steps == ["반입 설명", "사다리 설명", "보수 설명"]
    card = next(c for c in r.codes if c.code == "공통-5")
    assert card.permit and card.accidents == "아차사고 2건" and card.steps[0].startswith("안전작업계획서")

    tags = [s["tag"].split(" · ")[0] for s in outputs.slides_for(r)]
    assert tags == ["아침 안전교육", "오늘 작업 순서 1/1", "오늘의 주의작업", "필수 보호구", "체크포인트 1", "물질안전보건자료", "전달사항"]
    slides = outputs.slides_for(r)
    assert slides[1]["say"] == "반입 설명 사다리 설명 보수 설명"  # 짧은 단계 줄은 한 장에 묶고 대본을 이어 읽음
    assert "안전작업허가증" in slides[2]["say"] and "아차사고 2건" in slides[2]["say"]
    assert slides[5]["body"][0] == "화학제품: 노루페인트 신나"  # '공구 매뉴얼'은 뺌
    assert "전달사항: 우천 시 작업 중지" in slides[-1]["body"]
    assert _opinions(["코드 (건축-9) 누락"], ["건축-1"]) == ["코드 (건축-9) 누락"]  # 계획서에 없는 코드면 살림


def test_step_opinions_need_plan_code_and_checkpoint_cap():
    from app.briefing import outputs
    from app.briefing.review import _grounded

    assert _grounded(["순서가 이상함", "전원 차단 단계 없음 (설비-11 표준 공정순서)", "보양 없음 (건축-1 표준 공정순서)"],
                     ["건축-1"]) == ["보양 없음 (건축-1 표준 공정순서)"]
    cps = [{"title": f"이동 {n}", "detail": "주의", "code": "공통-1"} for n in range(3)]
    r = build_briefing(FakeLLM({"step_review": [], "safety_review": [], "suggest_codes": [], "checkpoints": cps}, None), _plan(), _table_obj())
    assert [c.code for c in r.checkpoints] == ["공통-1", "공통-1"]  # 한 코드는 둘까지
    assert outputs.display_steps(["□ 작업순서 -바닥보수:재료준비→보수부위 확인", "-천정보수: 발판 설치 ->보수", "□ 작업방법 -육안점검"]) == \
        ["바닥보수:재료준비 → 보수부위 확인", "천정보수: 발판 설치 → 보수"]



def test_step_slides_one_card_per_task_with_image(tmp_path, monkeypatch):
    from PIL import Image

    from app.briefing import illust, outputs

    monkeypatch.setattr(illust, "CHOSEN_DIR", tmp_path)
    Image.new("RGB", (8, 8)).save(tmp_path / "단계-4.jpg")  # 천정 보수
    Image.new("RGB", (8, 8)).save(tmp_path / "단계-40.jpg")  # 정리정돈
    r = build_briefing(FakeLLM(None, None), _plan(), _table_obj())
    r.plan.steps = ["□ 작업순서 -천정보수작업: 재료준비 → 작업발판 등 설치 → 정리정돈", "-작업장 정리정돈: 재료준비 ⇒ 주변정리", "□ 작업방법 -육안"]
    r.script_steps = []  # 대본이 없으면 줄마다 기본 문장
    cards = outputs.step_slides(r)
    assert [c["title"] for c in cards] == ["천정보수작업", "작업장 정리정돈"]
    assert cards[0]["body"] == ["재료준비", "작업발판 등 설치", "정리정돈"]
    assert cards[0]["image"].endswith("단계-4.jpg")  # 작업명(천정)이 공통 단계(정리정돈)보다 먼저
    assert cards[1]["image"].endswith("단계-40.jpg")
    assert cards[0]["say"] == "천정보수작업은 재료준비, 작업발판 등 설치, 정리정돈 순서로 진행합니다."


CASE_ROWS = [
    {"id": "SIF-1", "cateSeNm": "건설업", "sifLclsfNm": "4. 마감공사", "sifMclsfNm": "4.7 수장 작업", "sifSclsfNm": "4.7.2 수장 시공",
     "disasterType": "추락", "orgtNm": "사다리", "situation": None,
     "disasterOverview": "2023년 5월경 ○○현장에서 재해자가 A형 사다리 위에서 천장 작업 중 떨어져 사망",
     "disasterFactor": "『사다리 최상부』에서 작업하다 균형을 잃음", "dcrsCntrplnCn": "▶ 2인 1조 작업\n▶ 최상부 발판 사용 금지"},
    {"id": "SIF-2", "cateSeNm": "전업종", "sifLclsfNm": "제조업", "sifMclsfNm": "위생용종이제품제조업", "sifSclsfNm": "",
     "disasterType": None, "orgtNm": "생산설비", "situation": "비정형 작업(점검)",
     "disasterOverview": "2022년 OO공장에서 사다리를 옮기던 중 설비에 끼임", "disasterFactor": "", "dcrsCntrplnCn": "▶ 전원 차단"},
    {"id": "SIF-3", "cateSeNm": "건설업", "sifLclsfNm": "4. 마감공사", "sifMclsfNm": "4.1 조적, 미장 및 견출작업", "sifSclsfNm": "",
     "disasterType": "추락", "orgtNm": "슬라브단부", "situation": None,
     "disasterOverview": "2023년 ○○현장에서 옹벽 단부에서 자재 인양 중 떨어져 사망", "disasterFactor": "", "dcrsCntrplnCn": "▶ 안전난간"},
]


def test_similar_cases_match_code_terms_and_card(monkeypatch):
    from app.briefing import cases, outputs

    # 사다리: 기인물·개요 둘 다 '사다리'인 건설업 사례. SIF-2는 기인물·상황에 '사다리'가 없어(개요에만) 제외
    assert cases.best_case("공통-5", CASE_ROWS).id == "SIF-1"
    assert cases.best_case("건축-2", CASE_ROWS) is None  # '미장'이 공종 분류에만 있고 개요에 없으면 다른 작업 사고
    assert cases.best_case("공통-1", CASE_ROWS) is None  # 검색어 없는 코드(이동·출퇴근·사무)는 사례를 안 붙임
    k = cases.best_case("공통-5", CASE_ROWS)
    assert k.measures == ["2인 1조 작업", "최상부 발판 사용 금지"] and k.factor.startswith("사다리 최상부")
    assert cases.speak_overview(k.overview).startswith("2023년 5월경 한 현장에서 작업자가")

    monkeypatch.setattr(cases, "load_cases", lambda: tuple(CASE_ROWS))
    plan = _plan()
    plan.risk_codes.append("공통-5")
    r = build_briefing(FakeLLM(None, None), plan, _table_obj())
    assert [c.id for c in r.cases] == ["SIF-1"]
    slides = outputs.slides_for(r)
    card = next(s for s in slides if s["tag"].startswith("비슷한 작업 사고사례"))
    assert card["title"] == "사다리 · 추락" and card["body"][0].startswith("사고: 2023년")
    assert "실제로 있었던" in card["say"] and "둘째, 최상부 발판 사용 금지." in card["say"]
    assert "비슷한 작업 사고사례" in outputs.briefing_markdown(r)


def test_card_resolution_option(tmp_path):
    from PIL import Image

    from app.briefing import video
    from app.schemas import BriefingRequest

    assert BriefingRequest(plan=_plan()).video_res == "1080p"
    for res, size in (("720p", (1280, 720)), ("1080p", (1920, 1080))):
        out = video.card(tmp_path / f"{res}.png", "태그", "제목", ["본문"], caption="자막", scale=video.scale_for(res))
        assert Image.open(out).size == size


def test_resume_pending_restarts_stuck_media(tmp_path, monkeypatch):
    """만들던 중 서버가 꺼져 pending으로 남은 브리핑만 서버 시작 때 다시 만든다."""
    from app.briefing import outputs

    monkeypatch.setattr(outputs, "root", lambda: tmp_path)
    started = []
    monkeypatch.setattr(outputs, "start_media", started.append)
    llm = FakeLLM({"step_review": [], "safety_review": [], "suggest_codes": [], "checkpoints": []}, {"opening": "", "points": [], "closing": ""})
    ids = {}
    for status in ("pending", "done", "error"):
        r = build_briefing(llm, _plan(), _table_obj())
        r.media = {"status": status}
        outputs.save_result(r)
        ids[status] = r.id
    assert outputs.resume_pending() == 1 and started == [ids["pending"]]


def test_topic_particle_ignores_trailing_parens():
    from app.briefing.review import topic

    assert [topic(w) for w in ("탱크 청소", "작업장 내 이동(도보)", "시스템설비-보일러(온수,난방)", "바닥보수작업")] == ["는", "은", "는", "은"]


def test_typecast_falls_back_to_sapi(tmp_path, monkeypatch):
    """타입캐스트가 실패하면(인터넷·한도) Windows 음성으로 대신해 음성 자료는 나온다."""
    from app.briefing import tts
    from app.config import get_settings

    s = get_settings()
    monkeypatch.setattr(s, "tts_engine", "typecast")
    monkeypatch.setattr(s, "typecast_api_key", "k")
    assert tts.engine() == "typecast"

    def boom(text, out):
        raise RuntimeError("타입캐스트 실패 401")

    monkeypatch.setattr(tts, "_typecast", boom)
    monkeypatch.setattr(tts, "_sapi", lambda text, out: out.write_bytes(b"x" * 200))
    assert tts.synthesize("안전", tmp_path / "a.wav").stat().st_size == 200
    monkeypatch.setattr(s, "typecast_api_key", "")
    assert tts.engine() != "typecast"  # 키가 없으면 쓰지 않는다


@pytest.fixture
def korail_dir(tmp_path, monkeypatch):
    """화면에서 올린 자료가 실제 Data/코레일 자료 대신 임시 폴더에 저장되게 한다."""
    from app.briefing import risk_table as rt
    from app.config import get_settings

    s = get_settings()
    monkeypatch.setattr(s, "korail_dir", tmp_path / "korail")
    monkeypatch.setattr(s, "using_dir", tmp_path / "using")
    rt.reload_risk_table()
    yield s.korail_dir
    rt.reload_risk_table()


def test_save_source_checks_form_and_keeps_backup(hwpx, korail_dir):
    from app.briefing import risk_table as rt

    assert rt.source_status()["ready"] is False
    data = hwpx.read_bytes()
    assert rt.save_source("risk", data) == 2
    dest = korail_dir / "6. 위험성평가표.hwpx"
    assert dest.read_bytes() == data and set(rt.risk_table()) == {"건축-1", "공통-5"}  # 올리자마자 다시 읽음
    st = rt.source_status()
    assert st["ready"] and st["codes"] == 2 and st["risk"]["present"] and not st["hazard"]["present"]

    rt.save_source("risk", data)  # 개정판을 다시 올리면 이전 파일은 .bak으로 하나 남김
    assert (korail_dir / "6. 위험성평가표.hwpx.bak").exists()

    with pytest.raises(ValueError, match="위험성평가표"):  # 양식이 아니면 저장하지 않고 기존 파일 유지
        rt.save_source("risk", b"not a zip")
    assert dest.read_bytes() == data and not (korail_dir / "6. 위험성평가표.hwpx.upload").exists()


def test_briefing_source_api(hwpx, korail_dir):
    from fastapi.testclient import TestClient

    from app import main

    c = TestClient(main.app)
    assert c.get("/briefing/source").json()["ready"] is False
    r = c.post("/briefing/source", files={"file": ("6._위험성평가표.hwpx", hwpx.read_bytes())})  # 이름이 달라도 확장자로 가림
    assert r.status_code == 200 and r.json()["kind"] == "risk" and r.json()["found"] == 2 and r.json()["ready"]
    assert (korail_dir / "6. 위험성평가표.hwpx").exists()
    assert c.post("/briefing/source", files={"file": ("x.pdf", b"%PDF")}).status_code == 400
    assert c.post("/briefing/source", files={"file": ("4. 대상 리스트.hwpx", b"broken")}).status_code == 400
