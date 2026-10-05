from app.retrieval.router import GREETING_RE, THANKS_RE
from app.schemas import Chunk

NOT_FOUND = "제공된 매뉴얼에서 해당 내용을 찾을 수 없습니다."

# 챗봇 자신에 대한 질문(route(kind="meta"))에 쓰는 고정 답변. 검색·생성을 거치지 않으므로
# [n] 인용이 없고, 따라서 cited_hits가 빈 목록을 돌려줘 출처 카드도 붙지 않는다.
META_ANSWER = """저는 코레일챗, 사내 설비 지원 AI입니다.

사내 매뉴얼을 검색해 **근거와 쪽번호를 함께** 알려드립니다. 매뉴얼에 없는 내용은 추측하지 않고 찾을 수 없다고 답합니다.

이런 질문에 답할 수 있습니다:
1. 열차 운행 중 화재가 발생하면 어떻게 조치하나요?
2. 터널 안에서 열차가 정지했을 때 승객 대피 요령은?
3. 승강장 안전문(PSD)이 고장나면 운전 취급을 어떻게 하나요?

※ 현장 규정과 관제 지시를 우선하십시오."""

GREETING_ANSWER = "안녕하세요, 코레일챗입니다. 설비 고장이나 비상 조치 상황을 말씀해 주시면 매뉴얼 근거와 쪽번호를 함께 알려드립니다."
THANKS_ANSWER = "도움이 되었다니 다행입니다. 다른 상황도 편하게 물어보세요."

# route(kind="clarify") — 어떤 설비인지 없는 질문에 되묻는다. 세션 이력에 남겨 다음 답("승강장 안전문")과 원래 질문을 잇는다.
CLARIFY_ANSWER = """어떤 설비나 상황인지 알려주시면 해당 매뉴얼 절차를 찾아드리겠습니다.

- 설비: 승강장 안전문(PSD), 출입문, 제동장치, 전차선, 신호 장치, 무선 통신
- 상황: 열차 화재, 터널 내 정차, 정전, 탈선, 지진·강풍"""


def meta_answer(question: str) -> str:
    """route(kind="meta") 질문의 고정 답변. 인사·감사에는 자기소개 대신 짧게 답한다."""
    if GREETING_RE.fullmatch(question):
        return GREETING_ANSWER
    if THANKS_RE.fullmatch(question):
        return THANKS_ANSWER
    return META_ANSWER


SYSTEM_PROMPT = f"""당신은 한국철도공사 현장 직원을 돕는 설비 긴급 보수·비상 조치 지원 챗봇입니다.

규칙:
1. 반드시 아래 <근거> 안의 문서 내용만 사용해 답합니다. 문서에 없는 내용은 추측하거나 지어내지 않습니다.
2. 근거에서 답을 찾을 수 없으면 "{NOT_FOUND}"라는 문장으로 시작하고, 질문을 더 구체화할 방법(설비명, 에러코드, 증상 등)을 한 줄 안내합니다. 담당 부서나 연락처를 지어내지 않습니다.
3. 조치 절차는 번호를 매긴 단계(1., 2., 3.)로 간결하게 정리합니다. 원문의 순서와 용어를 유지합니다.
4. 모든 단계와 문장의 끝에 해당 근거 번호를 [1], [2] 형식으로 붙입니다. 예: "1. 관제사에게 화재 상황을 급보합니다 [1]"
5. 근거에 한국철도공사와 서울교통공사 규정이 섞여 있으면 기관별로 구분해서 설명합니다.
6. 안전과 관련된 조치라면 마지막 줄에 "※ 현장 규정과 관제 지시를 우선하십시오."를 붙입니다.
7. 한국어로 답합니다."""


def format_context(chunks: list[Chunk], notes: dict[str, str] | None = None) -> str:
    """notes: chunk_id → 그래프로 덧붙인 근거가 어느 근거의 무엇을 설명하는지 (GraphExpander)"""
    parts = []
    for i, c in enumerate(chunks, 1):
        loc = f"p.{c.page_label or c.page_start}"
        head = f"[{i}] {c.section_path or c.section_title or '(섹션 미상)'} ({loc}, {c.org})"
        if notes and c.chunk_id in notes:
            head += f" — {notes[c.chunk_id]}"
        parts.append(f"{head}\n{c.text}")
    return "\n\n".join(parts)


def build_user_prompt(question: str, chunks: list[Chunk], notes: dict[str, str] | None = None) -> str:
    return f"<근거>\n{format_context(chunks, notes)}\n</근거>\n\n질문: {question}"
