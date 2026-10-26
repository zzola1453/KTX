from typing import Literal

from pydantic import BaseModel, Field

DocType = Literal["manual", "error_code", "repair_report", "glossary"]


class Chunk(BaseModel):
    """검색 단위. 수집 파이프라인이 만들고 Qdrant payload / BM25 인덱스에 그대로 들어간다."""

    chunk_id: str
    doc_id: str
    source_file: str  # Data/raw 기준 상대경로 (posix). 예: synthetic/manuals/M01_….md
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
    # 에러코드·고장 이력 문서용
    equipment: str | None = None
    error_code: str | None = None
    meta: dict = Field(default_factory=dict)  # 표 행의 나머지 열 (row, manual_ref, severity, date, result …)
    updated: str | None = None  # 재색인 때 본문이 바뀐 날짜 (YYYY-MM-DD)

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
    doc_type: str = "manual"
    url: str = ""  # 원문 보기 링크 (pdf 쪽, 자료실 섹션, 표 행)
    figures: list[str] = Field(default_factory=list)  # 그림 URL (/files/...)
    updated: str | None = None


class Case(BaseModel):
    """과거 유사 고장 사례 (고장 이력·작성된 보고서)."""

    id: str
    date: str | None = None
    location: str | None = None
    equipment: str | None = None
    error_code: str | None = None
    summary: str
    result: str | None = None
    downtime_min: int | None = None
    manual_ref: str | None = None
    url: str = ""


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    session_id: str | None = None
    top_k: int | None = Field(default=None, ge=1, le=20)
    org: str | None = Field(default=None, description="기관 필터 (예: 한국철도공사)")
    image: str | None = Field(default=None, max_length=8_000_000, description="현장 사진 data URL (VLM으로 설명 후 검색)")
    user: str | None = Field(default=None, max_length=50, description="사용자 이름·사번 (감사 로그)")
    form: str | None = Field(default=None, pattern=r"^F0[1-5]$", description="보고서 양식 지정 (F01~F05)")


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
    file: dict | None = Field(
        default=None, description="보고서 요청(route=report)이면 {id, title}. GET /reports/{id}/docx|md 로 내려받는다."
    )
    warnings: list[str] = Field(default_factory=list, description="고위험 작업·근거 부족 경고")
    cases: list[Case] = Field(default_factory=list, description="과거 유사 고장 사례")


class IngestResponse(BaseModel):
    files: list[str]
    chunks: int
    figures: int


class FeedbackRequest(BaseModel):
    session_id: str | None = None
    question: str = Field(..., max_length=2000)
    answer: str = Field(..., max_length=20000)
    rating: Literal[1, -1]
    comment: str | None = Field(default=None, max_length=2000)
    chunk_ids: list[str] = Field(default_factory=list)
    route: str | None = None
    user: str | None = Field(default=None, max_length=50)


class GlossaryItem(BaseModel):
    term: str
    abbr: str | None = None
    definition: str
    manual_ref: str | None = None


class ScenarioSummary(BaseModel):
    id: str
    title: str
    difficulty: str
    situation: str
    manual_ref: str | None = None


class GradeRequest(BaseModel):
    id: str
    answer: str = Field(..., min_length=1, max_length=4000)
    user: str | None = Field(default=None, max_length=50)


class GradeResponse(BaseModel):
    score: int = Field(ge=0, le=100)
    matched: list[str]
    missed: list[str]
    feedback: str
    expected_steps: list[str]
    manual_ref: str | None = None
    url: str = ""


class HandoverItem(BaseModel):
    question: str = Field(..., max_length=2000)
    answer: str = Field(..., max_length=20000)


class HandoverRequest(BaseModel):
    items: list[HandoverItem] = Field(..., min_length=1, max_length=50)
    from_user: str | None = Field(default=None, max_length=50)
    to_user: str | None = Field(default=None, max_length=50)
    note: str | None = Field(default=None, max_length=2000)


class LibraryItem(BaseModel):
    path: str  # Data/raw 기준 상대경로
    name: str
    kind: Literal["manual", "table", "form", "image", "scenario", "quote", "upload", "readme", "pdf", "other"]
    review: dict | None = None  # {status, note, user, updated}


class ReviewRequest(BaseModel):
    path: str = Field(..., max_length=300)
    section: str | None = Field(default=None, max_length=50, description="섹션 번호 또는 r-<행>. 없으면 파일 전체")
    status: Literal["ok", "wrong", "unchecked"]
    note: str | None = Field(default=None, max_length=2000)
    user: str | None = Field(default=None, max_length=50)
