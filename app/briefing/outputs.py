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
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from app.briefing import illust
from app.briefing.cases import SOURCE as CASE_SOURCE
from app.briefing.cases import repeats, speak_overview
from app.briefing.review import GENERIC_PREFIX, WORK_COMMON, display_steps, split_step, step_fallback, topic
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
# 음성·영상은 한 번에 하나씩: 아침에 여러 팀이 동시에 만들면 TTS(잠금)·ffmpeg·CPU를 나눠 쓰느라 모두 늦어진다. 순서대로 끝내는 편이 첫 건이 빠르다
_media_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="briefing-media")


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
    if p.steps:
        out.append("- 작업순서: " + " → ".join(p.steps))
    if caution := caution_codes(r):
        out.append("### 오늘의 주의작업 (안전보건상 위험정보)")
        out += [f"- {c.code} {c.name}: {' · '.join([*(['안전작업허가증 필요'] if c.permit else []), *([c.accidents] if c.accidents else [])])}"
                for c in caution]
    if r.cases:
        out.append(f"### 비슷한 작업 사고사례 (출처: {CASE_SOURCE})")
        for k in r.cases:
            out.append(f"- [{k.code}] {k.overview}")
            if k.factor:
                out.append(f"  - 원인: {k.factor}")
            out += [f"  - 대책: {m}" for m in k.measures]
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
        if c.steps:
            out.append(f"- 표준 공정순서(위험정보): {' → '.join(c.steps)}")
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


ACCIDENT_RANK = ("중대산업재해", "산업재해", "아차사고")


def caution_codes(r: BriefingResult) -> list:
    """오늘의 주의작업: 위험정보에 안전작업허가증 필요 또는 재해 기록이 있는 코드. 허가 작업 → 중대재해 → 산업재해 → 아차 순."""
    def rank(c):
        hit = next((i for i, w in enumerate(ACCIDENT_RANK) if w in c.accidents), len(ACCIDENT_RANK))
        return (not c.permit, hit)

    return sorted([c for c in r.codes if c.permit or c.accidents], key=rank)[:5]


def chemicals_and_rules(r: BriefingResult) -> tuple[list[str], list[str]]:
    """오늘 작업 코드(건축·설비·고소·공구…)의 화학제품·작업수칙. 이동·관용차·사무 코드의 수칙은 매일 같아서 뺀다."""
    work = [c for c in r.codes if not c.code.startswith(GENERIC_PREFIX) or c.code in WORK_COMMON] or r.codes
    # 코드마다 같은 제품을 한 줄에 몰아 적어서(시멘트, 타일본드) 제품 단위로 나눠 중복을 뺀다. 괄호 속 쉼표('주제, 경화제')는 안 나눈다
    chems = list(dict.fromkeys(x.strip() for c in work for line in c.chemicals if "매뉴얼" not in line
                               for x in re.split(r",(?![^()]*\))", line) if x.strip()))
    rules = list(dict.fromkeys(x for c in work for x in c.rules))
    return chems, rules


MAX_STEP_SLIDES = 6


def step_slides(r: BriefingResult) -> list[dict]:
    """계획서 작업순서 카드. '작업명: 흐름' 줄(계획서 대부분)은 줄마다 한 장 — 작업명을 제목, 흐름을 글머리, 작업에 맞는
    단계 그림(illust.step_image)을 오른쪽에. 짧은 단계 줄들은 넷씩 묶는다. 대본은 줄별 설명(script_steps)을 이어 읽는다."""
    lines = display_steps(r.plan.steps)
    if not lines:
        return []
    says = r.script_steps if len(r.script_steps) == len(lines) else None
    groups: list[list[int]] = []
    for i, line in enumerate(lines):
        head, parts = split_step(line)
        if (head and len(parts) > 1) or not groups or len(groups[-1]) >= 4 or len(" ".join(lines[k] for k in groups[-1])) > 120:
            groups.append([i])
        else:
            groups[-1].append(i)
    groups = groups[:MAX_STEP_SLIDES]
    if says is None and r.script_intro:  # 예전 결과: 설명 한 단락을 첫 카드에
        says = [r.script_intro] + [""] * (len(lines) - 1)
    out = []
    for n, g in enumerate(groups, 1):
        head, parts = split_step(lines[g[0]])
        single = len(g) == 1 and head and len(parts) > 1
        say = " ".join(x for x in ((says[k] if says else step_fallback(lines[k])) for k in g) if x)
        out.append({"tag": f"오늘 작업 순서 {n}/{len(groups)} · 작업계획서",
                    "title": head if single else "작업은 이렇게 진행합니다",
                    "body": parts[:8] if single else [lines[k] for k in g],
                    "say": say or step_fallback(lines[g[0]]), "small": True,
                    "image": illust.step_image(" ".join(lines[k] for k in g))})
    return out


def case_slides(r: BriefingResult) -> list[dict]:
    """비슷한 작업 사고사례 카드: 사고 개요(원문) → 원인 → 감소대책 둘. 낭독은 개요를 읽기 좋게 고친 것 + 대책."""
    names = {c.code: c.name for c in r.codes}
    out = []
    for n, k in enumerate(r.cases, 1):
        title = " · ".join(x for x in (k.cause, k.type) if x) or f"{names.get(k.code, k.code)} 사고"
        cause = [f"원인: {k.factor}"] if k.factor and not repeats(k.factor, k.overview) else []
        body = [f"사고: {k.overview}", *cause, *(f"대책: {m}" for m in k.measures[:2])]
        say = f"다른 현장에서 실제로 있었던 {names.get(k.code, '비슷한 작업')} 사고입니다. {speak_overview(k.overview)}"
        if k.measures:
            say += " 예방 대책은 " + " ".join(f"{n}, {m.rstrip('.')}." for n, m in zip(("첫째", "둘째"), k.measures[:2]))
        out.append({"tag": f"비슷한 작업 사고사례 {n}/{len(r.cases)} · 산업안전보건공단", "title": title, "body": body,
                    "say": say, "small": True, "warn": True, "image": illust.image_for(k.code)})
    return out


def slides_for(r: BriefingResult) -> list[dict]:
    """영상 카드: 표지 → 오늘 작업 순서(계획서) → 주의작업 → 비슷한 작업 사고사례 → 보호구 → 체크포인트들 → MSDS·작업수칙 → 전달사항·마무리.
    표지·체크포인트·마무리 narration은 script_parts와 1:1, 작업 순서는 script_steps(줄별), 주의작업·보호구·MSDS는 자료에서 만든 고정 문장."""
    parts = r.script_parts or []
    opening, points, closing = (parts[0], parts[1:-1], parts[-1]) if len(parts) >= 2 else ("", [], "")
    p = r.plan
    head = [*p.tasks[:4], *([f"관리감독자 {p.supervisor}"] if p.supervisor else [])]
    slides = [{"tag": f"아침 안전교육 · {p.date or ''}".strip(" ·"), "title": p.site or "오늘의 작업",
               "body": head, "say": opening}]
    slides += step_slides(r)
    if caution := caution_codes(r):
        body, say = [], ["오늘 작업 중 특히 주의할 작업입니다."]
        for c in caution:
            notes = [*(["안전작업허가증 필요"] if c.permit else []), *([c.accidents] if c.accidents else [])]
            body.append(f"{c.code} {c.name} — {' · '.join(notes)}")
            if c.permit:
                say.append(f"{c.name}{topic(c.name)} 안전작업허가증이 필요한 작업입니다.")
            if c.accidents:
                say.append(f"{c.name}{topic(c.name)} 우리 사업소에서 {c.accidents}이 있었던 작업입니다.")
        say.append("허가와 안전조치를 확인하기 전에는 작업을 시작하지 마십시오.")
        slides.append({"tag": "오늘의 주의작업 · 안전보건상 위험정보", "title": "허가 작업·재해 기록 작업",
                       "body": body, "say": " ".join(say), "warn": True})
    slides += case_slides(r)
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
    chems, rules = chemicals_and_rules(r)
    if chems or rules:
        say = []
        if chems:
            say.append(f"오늘 사용하는 화학제품은 {', '.join(chems[:3])}입니다. 사용 전 물질안전보건자료의 취급 방법과 보호구, 응급조치를 확인하십시오.")
        if rules:
            say.append(f"관련 작업수칙은 {', '.join(rules[:3])}입니다.")
        slides.append({"tag": "물질안전보건자료 · 작업수칙", "title": "화학제품과 작업수칙 확인",
                       "body": [*([f"화학제품: {', '.join(chems[:6])}"] if chems else []), *(f"작업수칙: {x}" for x in rules[:4])],
                       "say": " ".join(say)})
    slides.append({"tag": "전달사항 · 마무리", "title": "안전하지 않으면 작업하지 않는다",
                   "body": [*([f"전달사항: {p.notes}"] if p.notes else []), "보호구 착용 상호 확인", "이상 발견 시 즉시 작업 중지·보고"],
                   "say": closing or "안전하지 않으면 작업하지 않는다. 오늘도 안전하게 작업합시다.", "warn": True})
    return slides


def make_media(r: BriefingResult) -> dict:
    """카드별 음성 → 전체 wav(이어 붙임) + 슬라이드 mp4."""
    from app.briefing import tts, video

    d = root() / r.id
    subs = get_settings().briefing_subtitles
    slides = slides_for(r)
    scale = video.scale_for(r.video_res)  # 720p / 1080p (검토 전 화면에서 고름)
    frames, wavs, gaps, cues, t = [], [], [], [], 0.0
    for i, s in enumerate(slides):
        style = {"warn": s.get("warn", False), "image": s.get("image"), "small": s.get("small", False), "scale": scale}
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
        for p in [*(root() / bid).glob("_f*.png"), *(root() / bid).glob("_say*.wav")]:  # 중간에 실패하면 조각 파일이 남는다
            p.unlink(missing_ok=True)
    save_result(r)


def start_media(bid: str) -> None:
    _media_pool.submit(_media_job, bid)


def resume_pending() -> int:
    """서버 시작 때: 만들던 중 서버가 꺼진 브리핑(status=pending)을 다시 만든다.
    그대로 두면 화면은 '만드는 중'에서 멈추고, remake_media도 pending이라 거절해 되살릴 길이 없었다."""
    n = 0
    for d in root().iterdir() if root().exists() else []:
        if ID_RE.fullmatch(d.name) and (r := load_result(d.name)) and r.media.get("status") == "pending":
            start_media(r.id)
            n += 1
    return n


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


def remake_media(bid: str, video_res: str | None = None) -> BriefingResult | None:
    """보관 기간이 지나 지운 음성·영상을 검토 결과로 다시 만든다(LLM을 다시 부르지 않음). video_res를 주면 그 화질로."""
    from app.briefing.tts import tts_available

    r = load_result(bid)
    if not r or r.media.get("status") == "pending" or not tts_available():
        return r
    if video_res:
        r.video_res = video_res
    r.media = {**r.media, "status": "pending"}
    save_result(r)
    start_media(r.id)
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
        start_media(r.id)
    return r


def result_json(r: BriefingResult) -> dict:
    return json.loads(r.model_dump_json())
