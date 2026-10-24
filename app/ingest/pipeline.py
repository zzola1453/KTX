"""Data/raw 의 문서를 읽어 청크 JSONL, 그림, Qdrant 컬렉션, BM25 인덱스를 만든다."""

import hashlib
import json
import logging
import re
from datetime import date
from pathlib import Path

from app.config import get_settings
from app.ingest.chunker import chunk_markdown, chunk_pages
from app.ingest.error_codes import TABLE_LOADERS
from app.ingest.loader import extract_figures, load_pdf, md_line
from app.retrieval.bm25 import BM25Index
from app.retrieval.embedder import Embedder
from app.retrieval.vector_store import VectorStore
from app.schemas import Chunk, IngestResponse

log = logging.getLogger(__name__)
TABLE_SUFFIXES = {".csv", ".xlsx"}
SKIP_DIRS = {"forms", "images", "training"}  # 양식·그림·훈련 시나리오는 색인하지 않는다 (자료실·훈련 화면이 직접 읽음)


def doc_id_for(path: Path) -> str:
    # 한글 파일명도 그대로 쓰되 공백·특수문자만 정리
    return re.sub(r"[^\w가-힣-]+", "_", path.stem).strip("_")


# 보고서 '참고 근거' 줄: "[1] 2.1.6 조치 불가 시 — synthetic/manuals/M05_….md p.2"
REPORT_REF_RE = re.compile(r"^\[\d+\]\s+(\d+(?:\.\d+)*)\s.*—\s+(\S+)\s+p\.", re.M)


def report_manual_ref(md: str) -> str | None:
    """보고서의 첫 참고 근거 → 'M05 2.1' (고장 이력 manual_ref와 같은 꼴). 없으면 None.
    manual_ref가 있어야 chat.case_related가 같은 섹션 질문에 이 보고서를 '과거 유사 사례'로 붙인다."""
    m = REPORT_REF_RE.search(md)
    if not m:
        return None
    sec, src = m[1], Path(m[2])
    if src.suffix == ".md":
        sec = ".".join(sec.split(".")[:2])  # Markdown 매뉴얼은 ## N.N 단위 청크 (chunk_markdown max_depth=2)
    return f"{src.stem.split('_')[0]} {sec}"


# 고장코드 표 행을 근거로 쓴 보고서: "[1] 승강장 안전문 PD-01 — synthetic/tables/error_codes.csv p.0"
REPORT_CODE_RE = re.compile(r"^\[\d+\]\s.*?([A-Za-z]{1,3}-?\d{1,4})\s+—\s+\S*error_codes\.", re.M)
# 고장·사고가 아닌 양식(F03 점검일지, F04 작업계획서, F05 인수인계서)은 색인은 하되 유사 사례로 잇지 않는다
NOT_CASE_RE = re.compile(r"점검\s*일지|작업\s*계획서|인수\s*인계")


def load_report(path: Path, report_id: str) -> Chunk:
    """작성된 보고서(.md) 한 건 = 청크 하나 (doc_type=repair_report)."""
    md = path.read_text(encoding="utf-8-sig")
    lines = md.splitlines()
    title = next((ln[2:].strip() for ln in lines if ln.startswith("# ")), path.stem)
    text = "\n".join(t for ln in lines if (t := md_line(ln)))
    doc_id = f"report_{report_id}"
    case = not NOT_CASE_RE.search(title)
    return Chunk(
        chunk_id=f"{doc_id}:0",
        doc_id=doc_id,
        source_file=f"reports/{report_id}/{path.name}",
        doc_type="repair_report",
        page_start=0,
        page_end=0,
        section_title=title,
        section_path=f"작성된 보고서 > {title}",
        text=text,
        error_code=(m[1].upper() if case and (m := REPORT_CODE_RE.search(md)) else None),
        meta={"id": report_id, "title": title, "manual_ref": report_manual_ref(md) if case else None},
    )


def build_chunks(raw_dir: Path, figures_dir: Path | None = None, reports_dir: Path | None = None) -> tuple[list[Chunk], int]:
    chunks: list[Chunk] = []
    n_fig = 0
    for path in sorted(p for p in raw_dir.rglob("*") if p.is_file()):
        rel = path.relative_to(raw_dir)
        if SKIP_DIRS & set(rel.parts[:-1]) or path.stem.upper() == "README":
            continue
        source_file = rel.as_posix()
        suffix = path.suffix.lower()
        if suffix == ".pdf":
            pages = load_pdf(path)
            doc_chunks = chunk_pages(pages, doc_id_for(path), source_file)
            chunks.extend(doc_chunks)
            if figures_dir is not None:
                cap_pages = {p.number for p in pages if p.captions}
                figs = extract_figures(path, figures_dir, cap_pages)
                n_fig += len(figs)
                (figures_dir / f"{doc_id_for(path)}_figures.json").write_text(
                    json.dumps(figs, ensure_ascii=False, indent=1), encoding="utf-8"
                )
            log.info("%s: %d pages -> %d chunks", source_file, len(pages), len(doc_chunks))
        elif suffix == ".md":
            doc_chunks = chunk_markdown(path, doc_id_for(path), source_file)
            chunks.extend(doc_chunks)
            log.info("%s: %d chunks", source_file, len(doc_chunks))
        elif suffix in TABLE_SUFFIXES:
            loader = TABLE_LOADERS.get(path.stem)
            if loader is None:
                log.warning("알 수 없는 표 %s 건너뜀 (지원: %s)", source_file, ", ".join(TABLE_LOADERS))
                continue
            doc_chunks = loader(path, doc_id_for(path), source_file)
            chunks.extend(doc_chunks)
            log.info("%s: %d rows", source_file, len(doc_chunks))
    if reports_dir is not None and reports_dir.is_dir():
        chunks.extend(load_report(p, p.parent.name) for p in sorted(reports_dir.glob("*/*.md")))
    return chunks, n_fig


def _section_key(c: Chunk) -> tuple[str, str]:
    # 표 행은 행 번호(chunk_id) 대신 이력 id·용어·코드로 비교한다. 중간에 행을 넣어도 뒤 행이 전부 '개정'으로 잡히지 않게
    m = c.meta or {}
    return c.doc_id, c.section_no or m.get("id") or m.get("term") or c.error_code or c.chunk_id


def _section_hashes(chunks: list[Chunk]) -> dict[tuple[str, str], str]:
    texts: dict[tuple[str, str], list[str]] = {}
    for c in chunks:
        texts.setdefault(_section_key(c), []).append(c.text)
    return {k: hashlib.sha1("\n".join(v).encode()).hexdigest() for k, v in texts.items()}


def mark_updated(chunks: list[Chunk], prev: list[Chunk] | None, today: str | None = None) -> list[dict]:
    """직전 색인과 섹션 본문 해시를 비교해 Chunk.updated를 채우고, 이번에 바뀐 섹션 목록을 돌려준다.

    처음 색인이거나 새로 들어온 문서는 None(개정이 아님). 기존 문서의 새·바뀐 섹션은 today, 그대로면 이전 값 유지.
    """
    if not prev:
        return []
    today = today or date.today().isoformat()
    old_hash, new_hash = _section_hashes(prev), _section_hashes(chunks)
    old_updated = {_section_key(c): c.updated for c in prev}
    old_docs = {c.doc_id for c in prev}
    changes: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for c in chunks:
        k = _section_key(c)
        if c.doc_id not in old_docs:
            continue
        if old_hash.get(k) == new_hash[k]:
            c.updated = old_updated[k]
            continue
        c.updated = today
        if k not in seen:
            seen.add(k)
            changes.append(_change(c, today, "changed" if k in old_hash else "added"))
    new_docs = {c.doc_id for c in chunks}
    for c in prev:
        k = _section_key(c)
        if c.doc_id in new_docs and k not in new_hash and k not in seen:
            seen.add(k)
            changes.append(_change(c, today, "removed"))
    return changes


def _change(c: Chunk, day: str, kind: str) -> dict:
    return {"date": day, "change": kind, "doc_id": c.doc_id, "source_file": c.source_file,
            "section_no": c.section_no, "section_title": c.section_title}


def track_changes(chunks: list[Chunk], chunks_path: Path, changes_path: Path) -> list[dict]:
    """chunks.jsonl을 덮어쓰기 전에 호출. 변경은 changes.json에 누적한다(최신이 앞)."""
    changes = mark_updated(chunks, read_jsonl(chunks_path) if chunks_path.exists() else None)
    if changes:
        old = json.loads(changes_path.read_text(encoding="utf-8")) if changes_path.exists() else []
        changes_path.parent.mkdir(parents=True, exist_ok=True)
        changes_path.write_text(json.dumps(changes + old, ensure_ascii=False, indent=1), encoding="utf-8")
    log.info("changed sections: %d", len(changes))
    return changes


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
    chunks, n_fig = build_chunks(s.raw_dir, s.figures_dir if extract_figs else None, s.using_dir / "reports")
    if not chunks:
        raise RuntimeError(f"{s.raw_dir} 에서 색인할 문서를 찾지 못했습니다.")
    track_changes(chunks, s.chunks_path, s.using_dir / "changes.json")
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
