"""FastAPI 진입점.  실행: uvicorn app.main:app --port 8000"""

import json
import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sse_starlette.sse import EventSourceResponse

from app.config import get_settings
from app.deps import get_service, reset_service
from app.generation.chat import cited_hits, is_found, to_sources
from app.ingest import pipeline
from app.retrieval.vector_store import VectorStore
from app.schemas import ChatRequest, ChatResponse, IngestResponse

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)

app = FastAPI(title="코레일챗 (ko-chat) API", version="0.1.0")

STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
# 출처 카드의 "원문 보기" 링크용 (브라우저 PDF 뷰어가 #page=N 을 처리)
app.mount("/files", StaticFiles(directory=get_settings().raw_dir, check_dir=False), name="files")


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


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
async def ingest() -> IngestResponse:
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
