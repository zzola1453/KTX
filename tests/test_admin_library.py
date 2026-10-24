"""통계 집계·자료실 검수 경로·훈련 순서 감점 — 외부 서비스 없이."""

import json

import pytest

from app.config import get_settings
from app.services import library, logs, training


@pytest.fixture
def tmp_logs(monkeypatch, tmp_path):
    monkeypatch.setattr(logs, "audit_path", lambda: tmp_path / "audit.jsonl")
    monkeypatch.setattr(logs, "feedback_path", lambda: tmp_path / "feedback.jsonl")
    monkeypatch.setattr(get_settings(), "review_path", tmp_path / "review.json")
    return tmp_path


def test_stats_not_found_total_and_trimmed_feedback(tmp_logs):
    for i in range(25):
        logs.append(logs.audit_path(), {"question": f"q{i}", "route": "manual", "found": False, "docs": []})
    logs.append(logs.audit_path(), {"question": "ok", "route": "meta", "found": True})
    logs.append(logs.feedback_path(), {"question": "q", "answer": "긴 답변" * 100, "rating": -1})
    s = logs.stats()
    assert s["total"] == 26 and s["not_found_total"] == 25 and len(s["not_found"]) == 20
    assert s["not_found"][0]["q"] == "q24"  # 최근 것부터
    assert s["feedback"]["down"] == 1 and "answer" not in s["feedback"]["recent"][0]


def test_review_key_is_canonical(tmp_logs):
    rel = "비상시조치.pdf"
    library.save_review("./" + rel, None, "ok", None, "홍")
    assert list(json.loads(get_settings().review_path.read_text(encoding="utf-8"))) == [rel]
    with pytest.raises(ValueError):
        library.save_review("../.env", None, "ok", None, None)


class QuoteLLM:
    def __init__(self, quotes):
        self.quotes = quotes

    def chat(self, messages, format=None):
        return json.dumps({"steps": [{"step": "", "quote": q} for q in self.quotes]})


SC = {"expected_steps": ["관제에 보고", "MR 압력 확인", "보조 공기압축기 기동"]}


def test_grade_order_penalty_and_junk_quote():
    answer = "1) 공기압축기를 기동 2) MR 압력을 확인 3) 관제에 보고"
    r = training.grade(QuoteLLM(["관제에 보고", "MR 압력을 확인", "공기압축기를 기동"]), SC, answer)
    assert len(r.matched) == 3 and r.score == 70 and "순서" in r.feedback  # 완전히 거꾸로 → 30점 감점
    # 단계와 낱말이 안 겹치는 인용('모르겠습니다')은 버린다
    r = training.grade(QuoteLLM(["모르겠습니다", "", ""]), SC, "모르겠습니다")
    assert r.score == 0 and r.matched == []
