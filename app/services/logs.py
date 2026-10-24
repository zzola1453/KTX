"""피드백(B4)·감사 로그(E2)를 JSONL로 쌓고 관리자 통계(/admin/stats)로 모은다."""

import json
import threading
from collections import Counter
from datetime import datetime
from pathlib import Path

from app.config import get_settings

_lock = threading.Lock()  # ponytail: 프로세스 하나(uvicorn 워커 1개) 기준. 워커를 늘리면 sqlite로 옮길 것


def audit_path() -> Path:
    return get_settings().using_dir / "audit.jsonl"


def feedback_path() -> Path:
    return get_settings().using_dir / "feedback.jsonl"


def append(path: Path, record: dict) -> None:
    record = {"ts": datetime.now().isoformat(timespec="seconds"), **record}
    line = json.dumps(record, ensure_ascii=False) + "\n"
    with _lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(line)


def read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with _lock:
        lines = path.read_text(encoding="utf-8").splitlines()
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:  # 쓰다 끊긴 줄
            continue
    return out


def stats(top: int = 10, recent: int = 20) -> dict:
    # ponytail: 요청마다 파일 전체를 읽는다. 수십만 줄이 넘으면 일 단위 집계 파일로
    audit, fb = read(audit_path()), read(feedback_path())
    return {
        "total": len(audit),
        "by_day": dict(sorted(Counter(r.get("ts", "")[:10] for r in audit).items())),
        "by_route": dict(Counter(r.get("route", "") for r in audit)),
        "by_doc": dict(Counter(d for r in audit for d in set(r.get("docs", []))).most_common()),
        "top_questions": [{"q": q, "n": n} for q, n in Counter(r.get("question", "").strip() for r in audit).most_common(top)],
        "not_found": [{"ts": r.get("ts"), "q": r.get("question")} for r in audit if r.get("found") is False][-recent:][::-1],
        "not_found_total": sum(r.get("found") is False for r in audit),  # 위 목록은 잘려서 비율 계산엔 이걸 쓴다
        "feedback": {
            "up": sum(r.get("rating") == 1 for r in fb),
            "down": sum(r.get("rating") == -1 for r in fb),
            "recent": [{k: v for k, v in r.items() if k != "answer"} for r in fb[-recent:][::-1]],  # 답변 원문(최대 2만 자)은 화면에 안 쓴다
        },
    }
