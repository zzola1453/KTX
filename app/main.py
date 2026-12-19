"""FastAPI 진입점.  실행: uvicorn app.main:app --port 8000"""

import json
import logging
import re
import subprocess
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sse_starlette.sse import EventSourceResponse

from app.config import get_settings
from app.deps import get_service, reset_service
from app.generation.chat import cited_hits, is_found, to_sources
from app.generation.report import report_path, save_handover, save_report
from app.ingest import pipeline
from app.retrieval.vector_store import VectorStore
from app.schemas import (
    ChatRequest,
    ChatResponse,
    FeedbackRequest,
    GlossaryItem,
    GradeRequest,
    GradeResponse,
    HandoverRequest,
    IngestResponse,
    LibraryItem,
    ReviewRequest,
    ScenarioSummary,
    BriefingRequest,
)
from app.services import estimate, library, logs, media, training

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)

log = logging.getLogger(__name__)


def _commit() -> str | None:
    """실행 중인 코드의 git 커밋. 배포 스크립트가 /health로 새 버전이 떴는지 확인한다.
    오프라인 설치(scripts/offline)는 git이 없으므로 묶음을 만들 때 적은 VERSION 파일을 읽는다."""
    root = Path(__file__).parent.parent
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=root,
                             capture_output=True, text=True, timeout=5)
        if sha := out.stdout.strip():
            return sha
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        return (root / "VERSION").read_text(encoding="utf-8").strip()[:7] or None
    except OSError:
        return None


COMMIT = _commit()


def _warm_up() -> None:
    """임베딩·LLM 모델을 미리 메모리에 올려 첫 질문이 모델 로딩을 기다리지 않게 한다."""
    try:
        svc = get_service()
        svc.retriever.embedder.embed_one("준비")
        # options(num_ctx)가 실제 질문과 달라야 할 이유가 없다. 다르면 첫 질문에서 모델을 다시 로드한다.
        svc.llm.client.generate(
            model=svc.llm.model, prompt="", options=svc.llm.options, keep_alive=svc.llm.keep_alive
        )
        log.info("모델 준비 완료: %s", svc.llm.model)
    except Exception as e:  # noqa: BLE001 — Ollama가 아직 안 떠 있어도 서버는 뜬다
        log.warning("모델 미리 올리기 실패 (첫 질문이 느릴 수 있음): %s", e)


def _warm_up_tts() -> None:
    """브리핑 음성(MeloTTS) 작업 프로세스를 미리 띄운다. 채팅 warm-up과 따로 — Ollama가 없어도 음성은 준비된다."""
    try:
        from app.briefing.tts import warm_up

        warm_up()
    except Exception as e:  # noqa: BLE001
        log.warning("음성 모델 미리 올리기 실패 (첫 브리핑 음성이 느릴 수 있음): %s", e)


@asynccontextmanager
async def lifespan(_: FastAPI):
    threading.Thread(target=_warm_up, daemon=True).start()
    threading.Thread(target=_warm_up_tts, daemon=True).start()
    from app.briefing.outputs import resume_pending

    if n := resume_pending():
        log.info("만들다 멈춘 브리핑 음성·영상 %d건을 다시 만듭니다", n)
    yield
    from app.briefing.tts import _melo

    _melo.close()


app = FastAPI(title="코레일챗 (ko-chat) API", version="0.1.0", lifespan=lifespan)

@app.middleware("http")
async def revalidate_ui(request: Request, call_next):
    # 브라우저가 옛 app.js를 휴리스틱 캐시로 계속 쓰면 업데이트 후 화면이 깨진다. 매번 ETag로 확인하게 한다.
    res = await call_next(request)
    if request.url.path in PAGES or request.url.path.startswith("/static/"):
        res.headers["Cache-Control"] = "no-cache"
    return res


STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
# 출처 카드의 "원문 보기" 링크용 (브라우저 PDF 뷰어가 #page=N 을 처리)
app.mount("/files", StaticFiles(directory=get_settings().raw_dir, check_dir=False), name="files")


PAGES = {"/": "index.html", "/admin": "admin.html", "/library": "library.html", "/training": "training.html"}


def _page(name: str) -> FileResponse:
    path = STATIC_DIR / name
    if not path.exists():
        raise HTTPException(404, "화면 파일이 없습니다.")
    return FileResponse(path)


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return _page("index.html")


@app.get("/admin", include_in_schema=False)
def admin_page() -> FileResponse:
    return _page("admin.html")


@app.get("/library", include_in_schema=False)
def library_page() -> FileResponse:
    return _page("library.html")


@app.get("/training", include_in_schema=False)
def training_page() -> FileResponse:
    return _page("training.html")


@app.get("/estimate", include_in_schema=False)
def estimate_page() -> FileResponse:
    return _page("estimate.html")


@app.get("/briefing", include_in_schema=False)
def briefing_page() -> FileResponse:
    return _page("briefing.html")


@app.get("/health")
def health() -> dict:
    s = get_settings()
    status = {"commit": COMMIT, "llm_model": s.llm_model, "embed_model": s.embed_model}
    try:
        status["indexed_chunks"] = VectorStore().count()
        status["qdrant"] = "ok"
    except Exception as e:  # noqa: BLE001
        status["qdrant"] = f"error: {e}"
    try:
        from ollama import Client

        models = {m.model for m in Client(host=s.ollama_url).list().models}
        status["ollama"] = "ok"
        status["models_ready"] = {m: any(x.startswith(m) for x in models) for m in (s.llm_model, s.embed_model)}
    except Exception as e:  # noqa: BLE001
        status["ollama"] = f"error: {e}"
    return status


# 같은 PC의 프록시(tailscale serve, 터널 등)를 거친 요청은 주소가 127.0.0.1로 보이지만 원격 사용자다. 이 헤더로 가려낸다.
PROXY_HEADERS = ("x-forwarded-for", "forwarded", "tailscale-user-login", "cf-connecting-ip")


def _from_server_pc(request: Request) -> bool:
    if request.client is None or request.client.host not in ("127.0.0.1", "::1", "localhost"):
        return False
    return not any(h in request.headers for h in PROXY_HEADERS)


@app.post("/ingest", response_model=IngestResponse)
async def ingest(request: Request) -> IngestResponse:
    # 재색인은 컬렉션을 지우고 다시 만들어 그동안 모든 사용자의 검색이 멈춘다. 서버 PC에서만 허용한다.
    if not _from_server_pc(request):
        raise HTTPException(403, "재색인은 서버 PC에서만 실행할 수 있습니다.")
    try:
        res = await run_in_threadpool(pipeline.run)
    except RuntimeError as e:
        raise HTTPException(400, str(e)) from e
    reset_service()
    return res


def _finish(svc, req: ChatRequest, question: str, notes: list[str], sid, rt, hits, answer: str, t0: float) -> dict:
    """답변 뒤처리: 인용 출처·보고서 파일·경고·유사 사례를 만들고 감사 로그를 남긴다. /chat과 SSE 'sources'가 같이 쓴다."""
    sources = to_sources(cited_hits(answer, hits), hits)
    found = is_found(answer)
    warnings, cases = svc.extras(question, rt, answer, hits)
    file = save_report(answer, sources, form=rt.form) if rt.kind == "report" and found else None
    logs.append(logs.audit_path(), {
        "user": req.user, "session_id": sid, "question": req.question, "route": rt.kind, "found": found,
        "chunk_ids": [s.chunk_id for s in sources], "docs": [s.source_file for s in sources],
        "elapsed_ms": round((time.perf_counter() - t0) * 1000),
    })
    return {
        "found": found,
        "sources": sources,
        "file": file,
        "warnings": list(dict.fromkeys(notes + warnings)),
        "cases": cases,
    }


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest) -> ChatResponse:
    t0 = time.perf_counter()
    svc = get_service()
    question, notes = await run_in_threadpool(svc.with_photo, req.question, req.image)
    sid, rt, hits, answer = await run_in_threadpool(
        svc.answer, question, req.session_id, req.top_k, req.org, req.form
    )
    extra = await run_in_threadpool(_finish, svc, req, question, notes, sid, rt, hits, answer, t0)
    return ChatResponse(answer=answer, session_id=sid, route=rt.kind, model=svc.llm.model, **extra)


@app.post("/chat/stream")
async def chat_stream(req: ChatRequest) -> EventSourceResponse:
    """SSE 이벤트: meta(session_id, route) → token(여러 번) → sources(found, sources, file, warnings, cases)"""
    t0 = time.perf_counter()
    svc = get_service()
    question, notes = await run_in_threadpool(svc.with_photo, req.question, req.image)
    sid, rt, hits, gen = await run_in_threadpool(
        svc.stream, question, req.session_id, req.top_k, req.org, req.form
    )

    def events():
        yield {"event": "meta", "data": json.dumps({"session_id": sid, "route": rt.kind, "model": svc.llm.model})}
        buf = []
        for tok in gen:
            buf.append(tok)
            yield {"event": "token", "data": tok}
        extra = _finish(svc, req, question, notes, sid, rt, hits, "".join(buf), t0)
        extra["sources"] = [s.model_dump() for s in extra["sources"]]
        extra["cases"] = [c.model_dump() for c in extra["cases"]]
        yield {"event": "sources", "data": json.dumps(extra, ensure_ascii=False)}

    return EventSourceResponse(events())


MIME = {"md": "text/markdown; charset=utf-8", "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}


@app.get("/reports/{rid}/{ext}")
def report_file(rid: str, ext: Literal["md", "docx"]) -> FileResponse:
    path = report_path(rid, ext)
    if path is None:
        raise HTTPException(404, "보고서 파일이 없습니다 (보관 기간 7일이 지났을 수 있습니다).")
    return FileResponse(path, media_type=MIME[ext], filename=path.name)


@app.post("/feedback")
def feedback(req: FeedbackRequest) -> dict:
    logs.append(logs.feedback_path(), req.model_dump())
    return {"ok": True}


@app.get("/admin/stats")
def admin_stats() -> dict:
    # ponytail: 인증 없음 (사내망 MVP). 사용자 계정이 생기면 관리자만
    return logs.stats()


@app.get("/glossary", response_model=list[GlossaryItem])
def glossary() -> list[GlossaryItem]:
    rows = getattr(get_service().retriever, "glossary", lambda: [])()
    return [GlossaryItem(**r) for r in rows if r.get("term") and r.get("definition")]


@app.get("/training/scenarios", response_model=list[ScenarioSummary])
def training_scenarios() -> list[ScenarioSummary]:
    return training.summaries()


@app.post("/training/grade", response_model=GradeResponse)
async def training_grade(req: GradeRequest) -> GradeResponse:
    sc = next((s for s in training.load_scenarios() if s.get("id") == req.id), None)
    if sc is None:
        raise HTTPException(404, "시나리오가 없습니다.")
    return await run_in_threadpool(training.grade, get_service().llm, sc, req.answer)


@app.post("/handover")
async def handover(req: HandoverRequest) -> dict:
    llm = get_service().llm
    f = await run_in_threadpool(save_handover, llm, req.items, req.from_user, req.to_user, req.note)
    return {"file": f}


@app.get("/library/tree", response_model=list[LibraryItem])
def library_tree() -> list[LibraryItem]:
    return library.tree()


@app.get("/library/review")
def library_review(path: str = Query(..., max_length=300)) -> dict:
    """파일의 검수 결과 전체 {section: {status, note, user, updated}}. section ""는 파일 전체."""
    try:
        path = library.canon(path)
    except ValueError:
        raise HTTPException(404, "자료가 없습니다.") from None
    return library.load_reviews().get(path, {})


@app.post("/library/review")
def library_review_save(req: ReviewRequest) -> dict:
    try:
        return library.save_review(req.path, req.section, req.status, req.note, req.user)
    except ValueError:
        raise HTTPException(404, "자료가 없습니다.") from None


@app.post("/stt")
async def stt(audio: UploadFile = File(...)) -> dict:
    if not media.stt_available():
        raise HTTPException(501, 'faster-whisper가 설치되지 않았습니다. pip install -e ".[stt]"')
    return {"text": await run_in_threadpool(media.transcribe, await audio.read())}


UPLOAD_TYPES = {".pdf", ".md", ".txt", ".docx", ".csv", ".xlsx"}
MAX_UPLOAD = 50 * 1024 * 1024
_ingest_lock = threading.Lock()  # 업로드가 겹쳐도 재색인은 한 번에 하나씩


async def _read_upload(file: UploadFile, types: set[str]) -> tuple[str, bytes]:
    name = Path(file.filename or "").name
    if Path(name).suffix.lower() not in types:
        raise HTTPException(400, f"지원하지 않는 파일입니다. 가능: {', '.join(sorted(types))}")
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "파일이 50MB를 넘습니다.")
    return name, data


def _add_to_index(path: Path) -> IngestResponse:
    with _ingest_lock:
        res = pipeline.add_file(path)
    reset_service()
    return res


@app.post("/library/upload")
async def library_upload(file: UploadFile = File(...)) -> dict:
    """자료실에 문서를 올리면 Data/raw/uploads/에 저장하고 그 파일만 색인에 더한다. 그 뒤로 채팅·보고서가 이 자료를 근거로 쓴다."""
    name, data = await _read_upload(file, UPLOAD_TYPES)
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip(" .") or "upload"
    dest = get_settings().raw_dir / "uploads" / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    try:
        res = await run_in_threadpool(_add_to_index, dest)
    except Exception as e:  # noqa: BLE001
        log.exception("업로드 재색인 실패")
        raise HTTPException(500, f"저장은 했지만 색인에 실패했습니다: {e}") from e
    return {"path": f"uploads/{name}", "chunks": res.chunks}  # 이 파일에서 나온 조각 수


@app.delete("/library/upload")
async def library_upload_delete(path: str = Query(..., max_length=300)) -> dict:
    """올린 자료(uploads/ 아래)만 지울 수 있다. 매뉴얼 등 원본 자료는 서버 PC에서 관리한다."""
    try:
        p = library.safe_path(path)
    except ValueError:
        raise HTTPException(404, "자료가 없습니다.") from None
    if not p.is_relative_to(library.raw_root() / "uploads"):
        raise HTTPException(403, "올린 자료만 지울 수 있습니다.")

    def remove():
        with _ingest_lock:
            pipeline.remove_file(p)
        reset_service()

    await run_in_threadpool(remove)
    return {"ok": True}


@app.post("/estimate/review")
async def estimate_review(
    file: UploadFile = File(...), vendor: str = Form("미지정 업체", max_length=100), tolerance: float = Form(10, ge=0, le=100),
    title: str | None = Form(None, max_length=200),
    diesel: float | None = Form(None, gt=0, le=10000),  # 경유 원/ℓ (매주 바뀌어 검토 때 입력)
    catalog: Literal["rail", "building"] = Form("rail"),
) -> dict:
    name, data = await _read_upload(file, {".xlsx", ".csv"})
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / name
        path.write_bytes(data)
        try:
            return await run_in_threadpool(
                estimate.review, path, vendor.strip() or "미지정 업체", tolerance / 100, get_service().llm, None,
                title or Path(name).stem, diesel, catalog,
            )
        except ValueError as e:
            raise HTTPException(400, str(e)) from e


@app.get("/estimate/review/{rid}")
def estimate_get(rid: str) -> dict:
    if (res := estimate.load_review(rid)) is None:
        raise HTTPException(404, "검토 결과가 없습니다.")
    return res


@app.post("/estimate/review/{rid}/report")
def estimate_report(rid: str) -> dict:
    if (res := estimate.load_review(rid)) is None:
        raise HTTPException(404, "검토 결과가 없습니다.")
    return save_report(estimate.report_markdown(res), [], form="F06")


@app.post("/estimate/auto")
async def estimate_auto(
    file: UploadFile = File(...), vendor: str = Form("미지정 업체", max_length=100), tolerance: float = Form(10, ge=0, le=100),
    title: str | None = Form(None, max_length=200), diesel: float | None = Form(None, gt=0, le=10000),
    catalog: Literal["rail", "building"] = Form("rail"),
) -> EventSourceResponse:
    """견적서 한 번 올리면 검토 → 원인 분석(에이전트) → 실정보고서 초안까지 이어서 만든다.
    SSE: review(검토 결과) → step*(에이전트 도구 실행) → final(원인 분석) → report({id, title}) | error.
    보고서는 '초안'이다. 금액·판정은 코드가 계산하고, 원인 분석 절에는 'AI 보조 분석, 담당자 검토 필요'가 붙는다."""
    from app.agent.estimate_agent import EstimateAgent

    name, data = await _read_upload(file, {".xlsx", ".csv"})
    vendor = vendor.strip() or "미지정 업체"
    svc = get_service()

    def events():
        import tempfile

        try:
            with tempfile.TemporaryDirectory() as d:
                path = Path(d) / name
                path.write_bytes(data)
                res = estimate.review(path, vendor, tolerance / 100, svc.llm, None, title or Path(name).stem, diesel, catalog)
            yield {"event": "review", "data": json.dumps(res, ensure_ascii=False)}
            for ev in EstimateAgent(svc.llm, svc.retriever).run(res):
                yield {"event": ev["type"], "data": json.dumps(ev, ensure_ascii=False)}
            f = save_report(estimate.report_markdown(estimate.load_review(res["id"])), [], form="F06")
            yield {"event": "report", "data": json.dumps(f, ensure_ascii=False)}
        except ValueError as e:  # 견적서 형식·기준 자료 문제 → 사용자에게 그대로 보여 준다
            yield {"event": "error", "data": json.dumps({"message": str(e)}, ensure_ascii=False)}
        except Exception as e:  # noqa: BLE001
            log.exception("견적 자동 검토 실패")
            yield {"event": "error", "data": json.dumps({"message": f"자동 검토 중 오류: {e}"}, ensure_ascii=False)}

    return EventSourceResponse(events())


@app.post("/estimate/review/{rid}/agent")
def estimate_agent(rid: str) -> EventSourceResponse:
    """견적 검토 에이전트(시제품). SSE: step(도구 실행마다: tool, label, item, observation, auto) → final(analysis, questions, dropped)
    결과는 검토 결과에 저장되어 이후 실정보고서에 '항목별 원인 분석'으로 들어간다."""
    from app.agent.estimate_agent import EstimateAgent

    if (res := estimate.load_review(rid)) is None:
        raise HTTPException(404, "검토 결과가 없습니다.")
    svc = get_service()

    def events():
        try:
            for ev in EstimateAgent(svc.llm, svc.retriever).run(res):
                yield {"event": ev["type"], "data": json.dumps(ev, ensure_ascii=False)}
        except Exception as e:  # noqa: BLE001
            log.exception("견적 에이전트 실패")
            yield {"event": "error", "data": json.dumps({"message": str(e)}, ensure_ascii=False)}

    return EventSourceResponse(events())


@app.get("/estimate/trends")
def estimate_trends(
    vendor: str | None = Query(None, max_length=100), catalog: Literal["rail", "building"] = Query("rail"),
) -> list[dict]:
    return estimate.trends(vendor, catalog=catalog)


# ── 아침 안전교육 브리핑 (app/briefing) ──
BRIEFING_TYPES = {".pdf", ".png", ".jpg", ".jpeg", ".hwpx", ".hwp", ".txt"}
_briefing_llm = None


def briefing_llm():
    """브리핑은 검색 색인이 필요 없어 ChatService(Qdrant·BM25)와 따로 LLM만 만든다."""
    global _briefing_llm
    if _briefing_llm is None:
        from app.generation.llm import LLM

        _briefing_llm = LLM(model=get_settings().briefing_llm_model)
    return _briefing_llm


# ── 브리핑 삽화 고르기 (/briefing/{bid}/{ext}보다 먼저 등록해야 'illust'가 브리핑 id로 잡히지 않는다) ──
@app.get("/briefing/illust", include_in_schema=False)
def illust_page() -> FileResponse:
    return _page("illust.html")


@app.get("/briefing/illust/list")
def illust_list() -> list[dict]:
    """코드별 삽화 후보(scripts/make_illustrations.py가 만든 것)와 고른 그림 여부."""
    from app.briefing import illust

    names = {}
    try:
        from app.briefing.risk_table import risk_table

        names = {c: v.name for c, v in risk_table().items()}
    except Exception:  # noqa: BLE001 — 위험성평가표가 없어도 그림은 고를 수 있다
        pass
    names |= illust.step_labels()  # 단계-N: 작업 단계 그림
    return [{**row, "name": names.get(row["code"], "")} for row in illust.listing()]


@app.get("/briefing/illust/cand/{code}/{n}")
def illust_candidate(code: str, n: int) -> FileResponse:
    from app.briefing import illust

    if (p := illust.candidate_path(code, n)) is None:
        raise HTTPException(404, "후보 그림이 없습니다.")
    return FileResponse(p)


@app.get("/briefing/illust/chosen/{code}")
def illust_chosen(code: str) -> FileResponse:
    from app.briefing import illust

    if (p := illust.image_for(code)) is None:
        raise HTTPException(404, "고른 그림이 없습니다.")
    return FileResponse(p, headers={"Cache-Control": "no-cache"})


@app.post("/briefing/illust/choose")
def illust_choose(body: dict) -> dict:
    """{code, n}: 후보 n번을 그 코드의 삽화로. n이 없거나 0이면 고른 그림을 뺀다."""
    from app.briefing import illust

    code, n = str(body.get("code", "")), int(body.get("n") or 0)
    if not illust.CODE_RE.match(code):
        raise HTTPException(400, "코드 형식이 아닙니다.")
    if n <= 0:
        illust.unchoose(code)
        return {"code": code, "chosen": False}
    try:
        illust.choose(code, n)
    except FileNotFoundError as e:
        raise HTTPException(404, str(e)) from e
    return {"code": code, "chosen": True}


@app.get("/briefing/source")
def briefing_source() -> dict:
    """위험성평가표·위험정보가 서버에 있는지 (안전교육 화면 상단 표시)."""
    from app.briefing.risk_table import source_status

    return source_status()


@app.post("/briefing/source")
async def briefing_source_upload(file: UploadFile = File(...), user: str = Form("", max_length=50)) -> dict:
    """사업소 담당자가 위험성평가표(.hwpx)·안전보건상 위험정보(.hwp)를 올린다. 양식을 확인한 뒤 원본 자리에 저장하고 다시 읽는다.
    코레일 자료라 저장소·설치 묶음에는 넣지 않고 이 서버에만 둔다."""
    from app.briefing.risk_table import SOURCE_KINDS, save_source, source_status

    name, data = await _read_upload(file, set(SOURCE_KINDS))
    kind = SOURCE_KINDS[Path(name).suffix.lower()]
    try:
        n = await run_in_threadpool(save_source, kind, data)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    log.info("브리핑 자료 교체: %s ← %s (%d개 코드, 올린 사람: %s)", kind, name, n, user.strip() or "미입력")
    return {"kind": kind, "file": name, "found": n, **source_status()}


@app.get("/briefing/codes")
def briefing_codes() -> list[dict]:
    """위험성평가표 코드 목록 (화면의 코드 편집 도움말)."""
    from app.briefing.risk_table import risk_table

    return [{"code": c.code, "name": c.name} for c in risk_table().values()]


@app.post("/briefing/read")
async def briefing_read(file: UploadFile = File(...)) -> dict:
    """작업계획서 파일 → 계획서 초안 목록. 스캔 PDF·사진은 비전 모델 OCR이라 쪽당 수십 초 걸린다."""
    from app.briefing import plan_reader

    name, data = await _read_upload(file, BRIEFING_TYPES)
    llm = briefing_llm()
    try:
        plans = await run_in_threadpool(plan_reader.read_file, name, data, llm.client, llm)
    except Exception as e:  # noqa: BLE001
        log.exception("작업계획서 읽기 실패")
        raise HTTPException(502, f"작업계획서를 읽지 못했습니다(비전 모델 {get_settings().briefing_vlm_model} 설치 확인): {e}") from e
    return {"file": name, "plans": [p.model_dump() for p in plans]}


@app.post("/briefing/review")
async def briefing_review(req: BriefingRequest) -> dict:
    """고친 계획서 → 검토·체크포인트·대본 + docx. 음성·영상은 백그라운드로 만들고 media.status로 알린다."""
    from app.briefing import outputs
    from app.briefing.review import build_briefing
    from app.briefing.risk_table import parse_codes, risk_table

    table = risk_table()
    if not table:
        raise HTTPException(503, "위험성평가표가 없습니다. 안전교육 화면 위쪽 '위험성평가 자료'에서 위험성평가표(.hwpx)를 올려 주세요.")
    plan = req.plan
    if plan.risk_text and not plan.risk_codes:
        plan.risk_codes = parse_codes(plan.risk_text)
    res = await run_in_threadpool(build_briefing, briefing_llm(), plan, table)
    res.author = req.author.strip()
    res.video_res = req.video_res
    return outputs.result_json(await run_in_threadpool(outputs.publish, res))


@app.get("/briefing/history")
def briefing_history(q: str = Query("", max_length=100)) -> list[dict]:
    """지난 브리핑(교육 기록) 목록, 최근 순."""
    from app.briefing import outputs

    return outputs.history(q)


@app.get("/briefing/{bid}/result")
def briefing_result(bid: str) -> dict:
    from app.briefing import outputs

    if (r := outputs.load_result(bid)) is None:
        raise HTTPException(404, "브리핑이 없습니다(보관 기간이 지났을 수 있습니다).")
    return outputs.result_json(r)


@app.post("/briefing/{bid}/media")
def briefing_remake_media(bid: str, res: Literal["720p", "1080p"] | None = None) -> dict:
    """보관 기간이 지나 지운 음성·영상을 다시 만든다. res(720p|1080p)를 주면 그 화질로."""
    from app.briefing import outputs

    if (r := outputs.remake_media(bid, res)) is None:
        raise HTTPException(404, "브리핑이 없습니다.")
    return r.media


@app.get("/briefing/{bid}/status")
def briefing_status(bid: str) -> dict:
    from app.briefing import outputs

    if (r := outputs.load_result(bid)) is None:
        raise HTTPException(404, "브리핑이 없습니다.")
    return r.media


@app.get("/briefing/{bid}/{ext}")
def briefing_file(bid: str, ext: Literal["docx", "wav", "mp4", "srt"]) -> FileResponse:
    from app.briefing import outputs

    if (p := outputs.file_path(bid, ext)) is None:
        raise HTTPException(404, "파일이 없습니다(아직 만드는 중일 수 있습니다).")
    return FileResponse(p, filename=p.name)


@app.get("/briefing/{bid}/card/{n}")
def briefing_card(bid: str, n: int) -> FileResponse:
    from app.briefing import outputs

    d = outputs.bdir(bid)
    p = d / f"card{n:02d}.png" if d and 0 <= n < 100 else None
    if not p or not p.exists():
        raise HTTPException(404, "카드가 없습니다.")
    return FileResponse(p)
