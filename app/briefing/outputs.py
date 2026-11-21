"""브리핑 결과 저장과 교육자료(docx·음성·슬라이드 영상) 생성.

Data/using/briefings/<id>/ 에 result.json, 브리핑.docx, 브리핑.wav, 브리핑.mp4, 카드 png를 둔다(7일 보관).
docx는 바로 만들고, 음성·영상은 수십 초 걸려 백그라운드 스레드로 만든 뒤 result.json의 media.status를 갱신한다.
"""

import json
import logging
import re
import threading
from pathlib import Path

from app.briefing import illust
from app.config import get_settings
from app.generation.prompts import now_label
from app.generation.report import _purge_old, fill_template, template_for
from app.schemas import BriefingResult

log = logging.getLogger(__name__)
ID_RE = re.compile(r"[0-9a-f]{32}")
FILES = {"docx": "브리핑.docx", "wav": "브리핑.wav", "mp4": "브리핑.mp4", "srt": "브리핑.srt"}
SENT_GAP, SLIDE_GAP = 0.3, 0.8  # 자막 조각 사이, 카드 사이 쉼(초)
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
    reviews = [f"- (작업순서) {x}" for x in r.step_review] + [f"- (안전조치) {x}" for x in r.safety_review]
    if r.unknown_codes:
        reviews.append(f"- 위험성평가표에 없는 코드: {', '.join(r.unknown_codes)} — 코드 확인 필요")
    sug = [c for c in r.codes if c.suggested]
    if sug:
        reviews.append(f"- 추가 권고 위험성평가: {', '.join(f'{c.code} {c.name}' for c in sug)}")
    out += reviews or ["- 특이사항 없음"]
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


def publish(r: BriefingResult, media: bool = True) -> BriefingResult:
    """result.json + docx를 저장하고, 음성·영상은 백그라운드로 만든다."""
    root().mkdir(parents=True, exist_ok=True)
    _purge_old(root())
    (root() / r.id).mkdir(parents=True, exist_ok=True)
    save_docx(r)
    from app.briefing.tts import tts_available

    r.media = {"docx": True, "status": "pending" if media and tts_available() else "off"}
    save_result(r)
    if r.media["status"] == "pending":
        threading.Thread(target=_media_job, args=(r.id,), daemon=True).start()
    return r


def result_json(r: BriefingResult) -> dict:
    return json.loads(r.model_dump_json())
