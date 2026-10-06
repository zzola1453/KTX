"""FastAPI 진입점.  실행: uvicorn app.main:app --port 8000"""

import json
import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sse_starlette.sse import EventSourceResponse

from app.config import get_settings
from app.deps import get_debug_service, get_service, reset_service
from app.generation.chat import cited_hits, is_found, to_sources
from app.ingest import pipeline
from app.retrieval.vector_store import VectorStore
from app.schemas import ChatRequest, ChatResponse, IngestResponse, TraceRequest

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

STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
# 출처 카드의 "원문 보기" 링크용 (브라우저 PDF 뷰어가 #page=N 을 처리)
app.mount("/files", StaticFiles(directory=get_settings().raw_dir, check_dir=False), name="files")


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/debug", include_in_schema=False)
def debug_page() -> FileResponse:
    """개발자용 추론 과정 화면"""
    return FileResponse(STATIC_DIR / "debug.html")


@app.post("/debug/trace")
async def debug_trace(req: TraceRequest) -> dict:
    """질문 하나를 돌리며 라우팅·재작성·검색·근거 선택·그래프 확장·답변의 중간 결과를 돌려준다."""
    svc = get_debug_service()
    t = await run_in_threadpool(svc.trace, req.question, req.session_id, req.org, req.graph, req.generate)
    t["graph_available"] = svc.expander is not None
    return t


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


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest) -> ChatResponse:
    svc = get_service()
    sid, rt, hits, answer = await run_in_threadpool(svc.answer, req.question, req.session_id, req.top_k, req.org)
    return ChatResponse(
        answer=answer,
        found=is_found(answer),
        sources=to_sources(cited_hits(answer, hits), hits),
        session_id=sid,
        route=rt.kind,
        model=svc.llm.model,
    )


@app.post("/chat/stream")
async def chat_stream(req: ChatRequest) -> EventSourceResponse:
    """SSE 이벤트: meta(session_id, route) → token(여러 번) → sources(인용 출처, found)"""
    svc = get_service()
    sid, rt, hits, gen = await run_in_threadpool(svc.stream, req.question, req.session_id, req.top_k, req.org)

    def events():
        yield {"event": "meta", "data": json.dumps({"session_id": sid, "route": rt.kind, "model": svc.llm.model})}
        buf = []
        for tok in gen:
            buf.append(tok)
            yield {"event": "token", "data": tok}
        answer = "".join(buf)
        payload = {"found": is_found(answer), "sources": [s.model_dump() for s in to_sources(cited_hits(answer, hits), hits)]}
        yield {"event": "sources", "data": json.dumps(payload, ensure_ascii=False)}

    return EventSourceResponse(events())
