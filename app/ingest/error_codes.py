"""에러코드 표 로더 (2단계, 데이터 수령 후 구현).

예상 입력: Data/raw/*.csv 또는 *.xlsx, 컬럼 = equipment, maker, code, symptom, cause, action
각 행을 Chunk(doc_type="error_code", error_code=..., equipment=...) 하나로 만들면
router.py 의 에러코드 경로가 Qdrant 필터(doc_type, error_code)로 정확 매칭을 우선한다.
"""

import logging
from pathlib import Path

from app.schemas import Chunk, ErrorCodeRecord

log = logging.getLogger(__name__)


def record_to_chunk(rec: ErrorCodeRecord, doc_id: str, source_file: str, row: int) -> Chunk:
    text = f"설비: {rec.equipment}\n제조사: {rec.maker or '-'}\n에러코드: {rec.code}\n증상: {rec.symptom}\n원인: {rec.cause}\n조치: {rec.action}"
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
    )


def load_error_code_table(path: Path) -> list[Chunk]:
    log.warning("에러코드 표 로더는 아직 구현되지 않았습니다(2단계): %s 건너뜀", path.name)
    return []
