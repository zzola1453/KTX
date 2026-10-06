from typing import Literal

from pydantic import BaseModel, Field

DocType = Literal["manual", "error_code", "repair_report"]


class Chunk(BaseModel):
    """검색 단위. 수집 파이프라인이 만들고 Qdrant payload / BM25 인덱스에 그대로 들어간다."""

    chunk_id: str
    doc_id: str
    source_file: str
    doc_type: DocType = "manual"
    page_start: int  # PDF 물리 페이지 (1-based)
    page_end: int
    page_label: str | None = None  # 인쇄 쪽번호 (예: "2-15")
    section_no: str | None = None  # 예: "2.3.4.3"
    section_title: str | None = None
    section_path: str = ""  # 예: "2 비상시 조치 > 2.3 사고의 조치 > 2.3.4 열차 화재"
    org: str = "공통"  # 한국철도공사 / 서울교통공사 / 공통
    text: str
    figure_refs: list[str] = Field(default_factory=list)
    table_refs: list[str] = Field(default_factory=list)
    # 에러코드 문서용 (현재 데이터 없음, 스키마만 유지)
    equipment: str | None = None
    error_code: str | None = None

    def embed_text(self) -> str:
        head = self.section_path or ""
        return f"{head}\n{self.text}" if head else self.text


class ErrorCodeRecord(BaseModel):
    """에러코드 표 1행. 코레일 데이터 수령 후 CSV/XLSX 로더에서 사용 (2단계)."""

    equipment: str
    maker: str | None = None
    code: str
    symptom: str
    cause: str
    action: str


class Source(BaseModel):
    ref: int = Field(description="답변 본문의 [n] 인용 번호")
    chunk_id: str
    source_file: str
    section_no: str | None
    section_title: str | None
    section_path: str
    page_start: int
    page_end: int
    page_label: str | None
    org: str
    score: float
    snippet: str


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    session_id: str | None = None
    top_k: int | None = Field(default=None, ge=1, le=20)
    org: str | None = Field(default=None, description="기관 필터 (예: 한국철도공사)")


class ChatResponse(BaseModel):
    answer: str
    found: bool = Field(
        description="근거 문서에서 답을 찾았는지 여부. False면 sources는 비어 있다. "
        "True여도 챗봇 자신에 대한 질문(route=meta)은 인용할 근거가 없어 sources가 빈 목록이다."
    )
    sources: list[Source]
    session_id: str
    route: str
    model: str


class TraceRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    session_id: str | None = None
    org: str | None = None
    graph: bool = Field(default=True, description="그래프 확장 사용 (graph.json이 있을 때)")
    generate: bool = Field(default=True, description="false면 근거까지만 만들고 답변 생성은 생략")


class IngestResponse(BaseModel):
    files: list[str]
    chunks: int
    figures: int
