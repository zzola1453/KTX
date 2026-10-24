"""FastAPI 진입점.  실행: uvicorn app.main:app --port 8000"""

import importlib.util
import json
import logging
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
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
)
from app.services import library, logs, media, training

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)

log = logging.getLogger(__name__)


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


@asynccontextmanager
async def lifespan(_: FastAPI):
    threading.Thread(target=_warm_up, daemon=True).start()
    yield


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


@app.get("/health")
def health() -> dict:
    s = get_settings()
    status = {"llm_model": s.llm_model, "embed_model": s.embed_model}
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


@app.post("/ingest", response_model=IngestResponse)
async def ingest(request: Request) -> IngestResponse:
    # 재색인은 컬렉션을 지우고 다시 만들어 그동안 모든 사용자의 검색이 멈춘다. 서버 PC에서만 허용한다.
    if request.client is None or request.client.host not in ("127.0.0.1", "::1", "localhost"):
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


# 업로드(multipart) 파서가 있을 때만 음성 입력을 연다. 없으면 화면은 Web Speech API로 대신한다
if importlib.util.find_spec("python_multipart") or importlib.util.find_spec("multipart"):
    from fastapi import File, UploadFile

    @app.post("/stt")
    async def stt(audio: UploadFile = File(...)) -> dict:
        if not media.stt_available():
            raise HTTPException(501, 'faster-whisper가 설치되지 않았습니다. pip install -e ".[stt]"')
        return {"text": await run_in_threadpool(media.transcribe, await audio.read())}
