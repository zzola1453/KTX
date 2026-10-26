"""표(CSV/XLSX) 로더: 에러코드·고장 이력·용어집. 행마다 Chunk 하나, 본문은 '항목: 값' 줄(BM25·임베딩 모두 읽기 좋게).

파일 이름(stem)으로 로더를 고른다(TABLE_LOADERS). `row`는 머리글 다음 1부터 센 데이터 행 번호.
에러코드 행은 doc_type="error_code"라 router.py 의 에러코드 경로가 Qdrant 필터로 정확 매칭을 우선한다.
"""

import csv
import io
import logging
from collections.abc import Callable
from pathlib import Path

from app.schemas import Chunk, ErrorCodeRecord

log = logging.getLogger(__name__)


def read_rows(path: Path) -> list[dict[str, str]]:
    if path.suffix.lower() == ".xlsx":
        try:
            import openpyxl
        except ImportError:
            log.warning("openpyxl 미설치: %s 건너뜀", path.name)
            return []
        ws = openpyxl.load_workbook(io.BytesIO(path.read_bytes()), read_only=True, data_only=True).active
        rows = [["" if v is None else str(v) for v in r] for r in ws.iter_rows(values_only=True)]
        if not rows:
            return []
        head = [h.strip() for h in rows[0]]
        return [dict(zip(head, r, strict=False)) for r in rows[1:] if any(v.strip() for v in r)]
    with path.open(encoding="utf-8-sig", newline="") as f:
        return [
            {(k or "").strip(): (v or "").strip() for k, v in r.items()}
            for r in csv.DictReader(f)
            if any((v or "").strip() for v in r.values())
        ]


def _lines(pairs: list[tuple[str, str | None]]) -> str:
    return "\n".join(f"{k}: {v}" for k, v in pairs if v)


def record_to_chunk(rec: ErrorCodeRecord, doc_id: str, source_file: str, row: int, extra: dict | None = None) -> Chunk:
    extra = extra or {}
    text = _lines([
        ("설비", rec.equipment), ("제조사", rec.maker or "-"), ("에러코드", rec.code), ("증상", rec.symptom),
        ("원인", rec.cause), ("조치", rec.action), ("등급", extra.get("severity")), ("관련 매뉴얼", extra.get("manual_ref")),
    ])
    return Chunk(
        chunk_id=f"{doc_id}:row{row}",
        doc_id=doc_id,
        source_file=source_file,
        doc_type="error_code",
        page_start=0,
        page_end=0,
        section_title=f"{rec.equipment} {rec.code}",
        section_path=f"에러코드 > {rec.equipment} > {rec.code}",
        text=text,
        equipment=rec.equipment,
        error_code=rec.code.upper(),
        meta={"severity": extra.get("severity"), "manual_ref": extra.get("manual_ref"), "maker": rec.maker, "row": row},
    )


def load_error_code_table(path: Path, doc_id: str, source_file: str) -> list[Chunk]:
    out = []
    for i, r in enumerate(read_rows(path), 1):
        if not r.get("code"):
            continue
        rec = ErrorCodeRecord(**{k: r.get(k, "") for k in ("equipment", "code", "symptom", "cause", "action")}, maker=r.get("maker") or None)
        out.append(record_to_chunk(rec, doc_id, source_file, i, r))
    return out


def load_failure_history(path: Path, doc_id: str, source_file: str) -> list[Chunk]:
    out = []
    for i, r in enumerate(read_rows(path), 1):
        g = r.get
        text = _lines([
            ("고장 이력", g("id")), ("일자", g("date")), ("장소", g("location")), ("설비", g("equipment")),
            ("고장코드", g("error_code")), ("증상", g("symptom")), ("원인", g("cause")), ("조치", g("action")),
            ("결과", g("result")), ("지연 시간(분)", g("downtime_min")), ("관련 매뉴얼", g("manual_ref")), ("담당", g("team")),
        ])
        dt = g("downtime_min") or ""
        meta = {k: g(k) or None for k in ("id", "date", "location", "equipment", "error_code", "result", "manual_ref", "team")}
        out.append(
            Chunk(
                chunk_id=f"{doc_id}:row{i}",
                doc_id=doc_id,
                source_file=source_file,
                doc_type="repair_report",
                page_start=0,
                page_end=0,
                section_title=" ".join(x for x in (g("date"), g("location"), g("equipment")) if x) or None,
                section_path=f"고장 이력 > {g('equipment') or '-'}",
                text=text,
                equipment=g("equipment") or None,
                error_code=(g("error_code") or "").upper() or None,
                meta={**meta, "downtime_min": int(dt) if dt.isdigit() else None, "row": i},
            )
        )
    return out


def load_glossary(path: Path, doc_id: str, source_file: str) -> list[Chunk]:
    out = []
    for i, r in enumerate(read_rows(path), 1):
        term = r.get("term")
        if not term:
            continue
        abbr = r.get("abbr") or None
        out.append(
            Chunk(
                chunk_id=f"{doc_id}:row{i}",
                doc_id=doc_id,
                source_file=source_file,
                doc_type="glossary",
                page_start=0,
                page_end=0,
                section_title=term,
                section_path=f"용어집 > {term}",
                text=_lines([("용어", f"{term} ({abbr})" if abbr else term), ("정의", r.get("definition")), ("관련 매뉴얼", r.get("manual_ref"))]),
                # definition은 HybridRetriever.glossary()가 쓴다
                meta={"term": term, "abbr": abbr, "definition": r.get("definition", ""), "manual_ref": r.get("manual_ref") or None, "row": i},
            )
        )
    return out


TABLE_LOADERS: dict[str, Callable[[Path, str, str], list[Chunk]]] = {
    "error_codes": load_error_code_table,
    "failure_history": load_failure_history,
    "glossary": load_glossary,
}


def load_any_table(path: Path, doc_id: str, source_file: str, max_rows: int = 20) -> list[Chunk]:
    """이름을 모르는 표(업로드한 엑셀, 품셈·단가표 등). 첫 열 값이 같은 연속 행을 한 청크로 묶는다(품셈 공종 하나 = 한 청크).
    본문은 행마다 '열: 값' 줄이라 BM25·임베딩 모두 읽기 좋다."""
    rows = read_rows(path)
    if not rows:
        return []
    key = next(iter(rows[0]))
    groups: list[list[dict]] = []
    for r in rows:
        if groups and groups[-1][0].get(key) == r.get(key) and len(groups[-1]) < max_rows:
            groups[-1].append(r)
        else:
            groups.append([r])
    out = []
    for i, g in enumerate(groups, 1):
        title = " ".join(v for v in list(g[0].values())[:3] if v)[:60]
        out.append(Chunk(
            chunk_id=f"{doc_id}:g{i}", doc_id=doc_id, source_file=source_file, doc_type="manual",
            page_start=0, page_end=0, section_title=title, section_path=f"{path.stem} > {title}",
            text="\n\n".join(_lines(list(r.items())) for r in g), meta={"row": i},
        ))
    return out
