"""브리핑 결과 저장과 교육자료(docx·음성·슬라이드 영상) 생성.

Data/using/briefings/<id>/ 에 result.json, 브리핑.docx, 브리핑.wav, 브리핑.mp4, 브리핑.srt, 카드 png를 둔다.
교육 기록이라 result.json·docx는 BRIEFING_KEEP_DAYS(기본 3년), 큰 음성·영상·카드는 BRIEFING_MEDIA_DAYS(기본 7일) 보관 —
지운 음성·영상은 화면에서 '다시 만들기'로 검토 결과에서 다시 만든다(remake_media).
docx는 바로 만들고, 음성·영상은 수십 초 걸려 백그라운드 스레드로 만든 뒤 result.json의 media.status를 갱신한다.
"""

import json
import logging
import re
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path

from app.briefing import illust
from app.config import get_settings
from app.generation.prompts import now_label
from app.generation.report import fill_template, template_for
from app.schemas import BriefingResult

log = logging.getLogger(__name__)
ID_RE = re.compile(r"[0-9a-f]{32}")
FILES = {"docx": "브리핑.docx", "wav": "브리핑.wav", "mp4": "브리핑.mp4", "srt": "브리핑.srt"}
SENT_GAP, SLIDE_GAP = 0.3, 0.8  # 자막 조각 사이, 카드 사이 쉼(초)
# 체크포인트는 위험성평가표 코드에 묶이지만, 작업순서·안전조치 의견은 모델이 근거 없이 쓴 것이라 확정 사항처럼 보이지 않게 한다
OPINION_NOTE = "아래는 AI가 계획서를 읽고 낸 참고 의견으로, 근거 자료에 묶여 있지 않습니다. 관리감독자가 확인한 뒤 반영하십시오."
MEDIA_FILES = ("브리핑.wav", "브리핑.mp4", "브리핑.srt")
_lock = threading.Lock()  # result.json 쓰기


def root() -> Path:
    return get_settings().using_dir / "briefings"


def bdir(bid: str) -> Path | None:
    return root() / bid if ID_RE.fullmatch(bid) else None


def save_result(r: BriefingResult) -> None:
    d = root() / r.id
    d.mkdir(parents=True, exist_ok=True)
    with _lock:
        (d / "result.json").write_text(r.model_dump_json(), encoding="utf-8")


def load_result(bid: str) -> BriefingResult | None:
    d = bdir(bid)
    if not d or not (d / "result.json").exists():
        return None
    return BriefingResult.model_validate_json((d / "result.json").read_text(encoding="utf-8"))


def file_path(bid: str, ext: str) -> Path | None:
    d = bdir(bid)
    p = d / FILES[ext] if d and ext in FILES else None
    return p if p and p.exists() else None


def briefing_markdown(r: BriefingResult) -> str:
    p = r.plan
    out = ["## 1. 작업 개요"]
    out += [f"- {t}" for t in p.tasks] or ["- (작업명 없음)"]
    if p.amount:
        out.append(f"- 작업량: {p.amount}")
    if p.workers:
        out.append(f"- 작업인원: {p.workers}")
    out.append("## 2. 핵심 체크포인트")
    out += [f"{n}. **{c.title}** — {c.detail} ({c.code})" for n, c in enumerate(r.checkpoints, 1)]
    out.append("## 3. 필수 보호구 · 공구")
    out.append(f"- 보호구: {', '.join(r.ppe) or '확인 필요'}")
    if r.tools:
        out.append(f"- 공구·장비: {', '.join(r.tools)}")
    out.append("## 4. 작업순서 · 안전조치 검토")
    checks = []
    if r.unknown_codes:
        checks.append(f"- 위험성평가표에 없는 코드: {', '.join(r.unknown_codes)} — 코드 확인 필요")
    sug = [c for c in r.codes if c.suggested]
    if sug:
        checks.append(f"- 추가 권고 위험성평가: {', '.join(f'{c.code} {c.name}' for c in sug)} (위험성평가표 항목)")
    opinions = [f"- (작업순서) {x}" for x in r.step_review] + [f"- (안전조치) {x}" for x in r.safety_review]
    if not checks and not opinions:
        out.append("- 특이사항 없음")
    if checks:
        out.append("### 위험성평가표 대조 결과")
        out += checks
    if opinions:
        out.append("### AI 참고 의견")
        out.append(f"- ※ {OPINION_NOTE}")
        out += opinions
    out.append("## 5. 위험성평가 세부 (계획서 코드 펼침)")
    for c in r.codes:
        out.append(f"### {c.code} {c.name}{' (추가 권고)' if c.suggested else ''}")
        rows = ["유해·위험요인 | 재해형태 | 안전보건조치"]
        rows += [f"{i['hazard']} | {i['accident']} | {'; '.join(i['measures'])}" for i in c.items]
        out += rows if len(rows) > 1 else ["- (항목 없음)"]
        out.append("")
    chems = [(c.code, x) for c in r.codes for x in c.chemicals]
    if chems:
        out.append("## 6. 물질안전보건자료(MSDS) · 장비 정보")
        out += [f"- [{code}] {x}" for code, x in chems]
        out.append("- ※ 화학물질은 해당 제품 MSDS의 취급·보호구·응급조치 항목을 작업 전 확인할 것")
    rules = sorted({x for c in r.codes for x in c.rules})
    if rules:
        out.append("## 7. 관련 작업수칙")
        out += [f"- {x}" for x in rules]
    return "\n".join(out)


def save_docx(r: BriefingResult) -> Path:
    p = r.plan
    doc = fill_template(
        {"제목": ", ".join(p.tasks[:3]) or "작업", "보고일시": now_label(), "관리번호": p.no, "작업장소": p.site,
         "관리감독자": p.supervisor},
        briefing_markdown(r), template_for("F07"),
    )
    out = root() / r.id / FILES["docx"]
    doc.save(out)
    return out


def slides_for(r: BriefingResult) -> list[dict]:
    """영상 카드: 표지 → 보호구 → 체크포인트들 → 마무리. narration은 script_parts와 1:1 (보호구 카드만 고정 문장)."""
    parts = r.script_parts or []
    opening, points, closing = (parts[0], parts[1:-1], parts[-1]) if len(parts) >= 2 else ("", [], "")
    p = r.plan
    slides = [{"tag": f"아침 안전교육 · {p.date or ''}".strip(" ·"), "title": p.site or "오늘의 작업",
               "body": p.tasks[:5], "say": opening}]
    if r.ppe:
        slides.append({"tag": "필수 보호구", "title": "작업 전 보호구 착용 확인", "body": r.ppe,
                       "say": f"오늘 필수 보호구는 {', '.join(r.ppe)}입니다.", "warn": True})
    by_code = {c.code: c for c in r.codes}
    for n, c in enumerate(r.checkpoints, 1):
        say = points[n - 1] if n - 1 < len(points) else f"{c.title}. {c.detail}"
        card = by_code.get(c.code)
        items = [i for i in (card.items if card else []) if i["measures"] and i["hazard"] not in c.title]  # 제목에 쓴 위험요인은 빼고
        extra = [f"{i['hazard']} → {', '.join(i['measures'][:2])}" for i in items[:3]]
        slides.append({"tag": f"체크포인트 {n} · {c.code} {card.name if card else ''}".rstrip(), "title": c.title,
                       "body": [c.detail, *extra], "say": say, "image": illust.image_for(c.code)})
    slides.append({"tag": "마무리", "title": "안전하지 않으면 작업하지 않는다", "body": ["보호구 착용 상호 확인", "이상 발견 시 즉시 작업 중지·보고"],
                   "say": closing or "안전하지 않으면 작업하지 않는다. 오늘도 안전하게 작업합시다.", "warn": True})
    return slides


def make_media(r: BriefingResult) -> dict:
    """카드별 음성 → 전체 wav(이어 붙임) + 슬라이드 mp4."""
    from app.briefing import tts, video

    d = root() / r.id
    subs = get_settings().briefing_subtitles
    slides = slides_for(r)
    frames, wavs, gaps, cues, t = [], [], [], [], 0.0
    for i, s in enumerate(slides):
        style = {"warn": s.get("warn", False), "image": s.get("image")}
        base = video.card(d / f"card{i:02d}.png", s["tag"], s["title"], s["body"], **style)  # 화면 미리보기용(자막 없음)
        chunks = (video.caption_chunks(s["say"]) if subs else [s["say"].strip()]) or [s["title"]]
        for j, text in enumerate(chunks):
            png = video.card(d / f"_f{i:02d}_{j:02d}.png", s["tag"], s["title"], s["body"], caption=text, **style) if subs else base
            wav = tts.synthesize(text, d / f"_say{i:02d}_{j:02d}.wav")
            sec, gap = tts.wav_seconds(wav), SENT_GAP if j < len(chunks) - 1 else SLIDE_GAP
            frames.append((png, sec + gap))
            wavs.append(wav)
            gaps.append(gap)
            cues.append((t, t + sec, text))
            t += sec + gap
    tts.concat_wavs(wavs, d / FILES["wav"], gaps)
    video.make_video(frames, d / FILES["wav"], d / FILES["mp4"])
    video.write_srt(cues, d / FILES["srt"])
    for p in [*wavs, *(png for png, _ in frames if png.name.startswith("_f"))]:
        p.unlink(missing_ok=True)
    return {"wav": True, "mp4": True, "srt": True, "cards": len(slides)}


def _media_job(bid: str) -> None:
    r = load_result(bid)
    if not r:
        return
    try:
        info = make_media(r)
        r.media = {**r.media, **info, "status": "done"}
    except Exception as e:  # noqa: BLE001
        log.exception("브리핑 음성·영상 생성 실패")
        r.media = {**r.media, "status": "error", "error": str(e)[:300]}
    save_result(r)


def _created(d: Path) -> float:
    """브리핑을 만든 시각(초). result.json은 음성 생성이 끝날 때 다시 써져 수정 시각을 못 쓴다."""
    try:
        c = json.loads((d / "result.json").read_text(encoding="utf-8")).get("created")
        if c:
            return datetime.fromisoformat(c).timestamp()
    except (OSError, ValueError):
        pass
    return d.stat().st_mtime


def purge() -> None:
    """보관 기간이 지난 브리핑은 통째로, 음성·영상 기간이 지난 것은 큰 파일만 지운다(검토 결과·docx는 교육 기록으로 남김)."""
    s = get_settings()
    now = time.time()
    for d in root().iterdir() if root().exists() else []:
        if not d.is_dir() or not ID_RE.fullmatch(d.name):
            continue
        age = (now - _created(d)) / 86400
        if age > s.briefing_keep_days:
            shutil.rmtree(d, ignore_errors=True)
        elif age > s.briefing_media_days and (d / MEDIA_FILES[1]).exists():
            for p in [*(d / n for n in MEDIA_FILES), *d.glob("card*.png")]:
                p.unlink(missing_ok=True)
            if r := load_result(d.name):
                r.media = {"docx": True, "status": "expired"}
                save_result(r)


def history(q: str = "", limit: int = 200) -> list[dict]:
    """지난 브리핑 목록(최근 순). q는 작업장소·작업명·관리번호·작성자·코드에서 찾는다."""
    rows = []
    for d in root().iterdir() if root().exists() else []:
        r = load_result(d.name) if ID_RE.fullmatch(d.name) else None
        if not r:
            continue
        p = r.plan
        hay = " ".join([p.no, p.site, p.date, r.author, *p.tasks, *(c.code for c in r.codes)])
        if q and q.strip() not in hay:
            continue
        rows.append({"id": r.id, "created": r.created or datetime.fromtimestamp(_created(d)).isoformat(timespec="minutes"),
                     "date": p.date, "site": p.site, "no": p.no, "tasks": p.tasks[:3], "author": r.author,
                     "codes": len(r.codes), "media": r.media.get("status", "")})
    rows.sort(key=lambda x: x["created"], reverse=True)
    return rows[:limit]


def remake_media(bid: str) -> BriefingResult | None:
    """보관 기간이 지나 지운 음성·영상을 검토 결과로 다시 만든다(LLM을 다시 부르지 않음)."""
    from app.briefing.tts import tts_available

    r = load_result(bid)
    if not r or r.media.get("status") == "pending" or not tts_available():
        return r
    r.media = {**r.media, "status": "pending"}
    save_result(r)
    threading.Thread(target=_media_job, args=(r.id,), daemon=True).start()
    return r


def publish(r: BriefingResult, media: bool = True) -> BriefingResult:
    """result.json + docx를 저장하고, 음성·영상은 백그라운드로 만든다."""
    root().mkdir(parents=True, exist_ok=True)
    purge()
    (root() / r.id).mkdir(parents=True, exist_ok=True)
    r.created = r.created or datetime.now().isoformat(timespec="minutes")
    save_docx(r)
    from app.briefing.tts import tts_available

    r.media = {"docx": True, "status": "pending" if media and tts_available() else "off"}
    save_result(r)
    if r.media["status"] == "pending":
        threading.Thread(target=_media_job, args=(r.id,), daemon=True).start()
    return r


def result_json(r: BriefingResult) -> dict:
    return json.loads(r.model_dump_json())
