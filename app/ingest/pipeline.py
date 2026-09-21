"""Data/raw 의 문서를 읽어 청크 JSONL, 그림, Qdrant 컬렉션, BM25 인덱스를 만든다."""

import json
import logging
import re
from pathlib import Path

from app.config import get_settings
from app.ingest.chunker import chunk_pages
from app.ingest.error_codes import load_error_code_table
from app.ingest.loader import extract_figures, load_pdf
from app.retrieval.bm25 import BM25Index
from app.retrieval.embedder import Embedder
from app.retrieval.vector_store import VectorStore
from app.schemas import Chunk, IngestResponse

log = logging.getLogger(__name__)
ERROR_TABLE_SUFFIXES = {".csv", ".xlsx"}


def doc_id_for(path: Path) -> str:
    # 한글 파일명도 그대로 쓰되 공백·특수문자만 정리
    return re.sub(r"[^\w가-힣-]+", "_", path.stem).strip("_")


def build_chunks(raw_dir: Path, figures_dir: Path | None = None) -> tuple[list[Chunk], int]:
    chunks: list[Chunk] = []
    n_fig = 0
    for path in sorted(raw_dir.iterdir()):
        suffix = path.suffix.lower()
        if suffix == ".pdf":
            pages = load_pdf(path)
            doc_chunks = chunk_pages(pages, doc_id_for(path), path.name)
            chunks.extend(doc_chunks)
            if figures_dir is not None:
                cap_pages = {p.number for p in pages if p.captions}
                figs = extract_figures(path, figures_dir, cap_pages)
                n_fig += len(figs)
                (figures_dir / f"{doc_id_for(path)}_figures.json").write_text(
                    json.dumps(figs, ensure_ascii=False, indent=1), encoding="utf-8"
                )
            log.info("%s: %d pages -> %d chunks", path.name, len(pages), len(doc_chunks))
        elif suffix in ERROR_TABLE_SUFFIXES:
            chunks.extend(load_error_code_table(path))
    return chunks, n_fig


def write_jsonl(chunks: list[Chunk], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for c in chunks:
            f.write(c.model_dump_json() + "\n")


def read_jsonl(path: Path) -> list[Chunk]:
    with path.open(encoding="utf-8") as f:
        return [Chunk.model_validate_json(line) for line in f if line.strip()]


def run(extract_figs: bool = True) -> IngestResponse:
    s = get_settings()
    chunks, n_fig = build_chunks(s.raw_dir, s.figures_dir if extract_figs else None)
    if not chunks:
        raise RuntimeError(f"{s.raw_dir} 에서 색인할 문서를 찾지 못했습니다.")
    write_jsonl(chunks, s.chunks_path)

    embedder = Embedder()
    vectors = embedder.embed([c.embed_text() for c in chunks])
    store = VectorStore()
    store.recreate(dim=len(vectors[0]))
    store.upsert(chunks, vectors)

    BM25Index(chunks).save(s.bm25_path)
    files = sorted({c.source_file for c in chunks})
    log.info("indexed %d chunks from %s", len(chunks), files)
    return IngestResponse(files=files, chunks=len(chunks), figures=n_fig)
