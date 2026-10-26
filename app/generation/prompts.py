import re
from datetime import datetime

from app.retrieval.router import GREETING_RE, THANKS_RE
from app.schemas import Chunk

NOT_FOUND = "제공된 매뉴얼에서 해당 내용을 찾을 수 없습니다."

# 챗봇 자신에 대한 질문(route(kind="meta"))에 쓰는 고정 답변. 검색·생성을 거치지 않으므로
# [n] 인용이 없고, 따라서 cited_hits가 빈 목록을 돌려줘 출처 카드도 붙지 않는다.
META_ANSWER = """저는 코레일챗, 사내 설비 지원 AI입니다.

사내 매뉴얼을 검색해 **근거와 출처를 함께** 알려드립니다. 매뉴얼에 없는 내용은 추측하지 않고 찾을 수 없다고 답합니다.

**할 수 있는 일**
1. **고장 조치 안내**: 설비·증상을 말하면 매뉴얼 절차를 단계별로 알려드립니다. 단계마다 체크하며 조치할 수 있습니다. 예: "승강기에 사람이 갇혔어요"
2. **고장코드 조회**: 표시창 코드를 입력하면 증상·원인·조치를 바로 보여드립니다. 예: "PT102 떴어"
3. **과거 유사 사례**: 같은 설비·코드의 과거 고장 이력과 당시 조치 결과를 함께 보여드립니다.
4. **안전 경고**: 전차선·고압·선로 출입·승강기 구출 등 위험 작업에는 경고를 붙입니다.
5. **보고서 작성**: 장애보고서·사고경위서·일일점검일지·선로작업계획서·교대인수인계서를 양식(Word)으로 만듭니다. 예: "오송역 선로전환기 전환 불능 장애 보고서 작성해줘"
6. **규정 조회**: 사고 보고 시한, 열차감시원 배치 기준 등 안전 규정을 찾아드립니다. 예: "인명 사상 사고는 몇 분 안에 보고해?"
7. **사진·음성 질문**: 현장 사진을 첨부하거나 마이크로 말해서 물어볼 수 있습니다.
8. **올린 자료로 답변**: 자료실에 PDF·Word·엑셀을 올리면 바로 그 자료를 근거로 답하고 보고서를 씁니다.

**다른 메뉴**
- 견적 검토: 업체 견적서(엑셀)를 올리면 표준품셈 기준 금액과 비교하고, 1식 항목을 재료비·노무비·경비로 나누고, 실정보고서 초안을 만듭니다.
- 자료실: 매뉴얼·도면·고장코드 표 원본을 보고 검수하고, 새 자료를 올립니다.
- 훈련: 비상 상황 시나리오에 답하면 채점해 드립니다.
- 교대 인수인계서: 오늘 대화를 골라 인수인계서로 정리합니다.

※ 현장 규정과 관제 지시를 우선하십시오."""

GREETING_ANSWER = "안녕하세요, 코레일챗입니다. 설비 고장이나 비상 조치 상황을 말씀해 주시면 매뉴얼 근거와 쪽번호를 함께 알려드립니다."
THANKS_ANSWER = "도움이 되었다니 다행입니다. 다른 상황도 편하게 물어보세요."

# route(kind="clarify") — 어떤 설비인지 없는 질문에 되묻는다. 세션 이력에 남겨 다음 답("승강장 안전문")과 원래 질문을 잇는다.
CLARIFY_ANSWER = """어떤 설비나 상황인지 알려주시면 해당 매뉴얼 절차를 찾아드리겠습니다.

- 차량: 판토그래프, 주차단기(VCB), 제동장치, 출입문, 객실 공조, 보조전원(SIV)
- 시설: 전차선, 선로전환기, 궤도회로·신호기, 레일·궤도, 승강기·에스컬레이터, 승강장 안전문
- 상황: 화재, 정전, 낙석, 사고 보고, 선로 작업 안전
- 고장코드가 떴다면 코드(예: PT101)를 입력해 주세요."""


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
2. 근거에서 답을 찾을 수 없으면(근거가 질문과 다른 설비·차종을 다루는 경우 포함) "{NOT_FOUND}"라는 문장으로 시작하고, 질문을 더 구체화할 방법(설비명, 에러코드, 증상 등)을 한 줄 안내합니다. 담당 부서나 연락처를 지어내지 않습니다.
   질문이 일상 표현("부러졌어요", "안 닫혀요")이어도 근거가 같은 설비·상황을 다루면 그 근거로 답합니다.
3. 조치 절차는 번호를 매긴 단계(1., 2., 3.)로 간결하게 정리합니다. 원문의 순서와 용어를 유지합니다.
4. 모든 단계와 문장의 끝에 해당 근거 번호를 [1], [2] 형식으로 붙입니다. 예: "1. (근거에 있는 조치) [1]"
5. 근거에 한국철도공사와 서울교통공사 규정이 섞여 있으면 기관별로 구분해서 설명합니다.
6. 안전과 관련된 조치라면 마지막 줄에 "※ 현장 규정과 관제 지시를 우선하십시오."를 붙입니다.
7. 한국어로만 답합니다. 중국어·영어 문장이나 번역문을 덧붙이지 않습니다."""


def format_context(chunks: list[Chunk]) -> str:
    parts = []
    for i, c in enumerate(chunks, 1):
        loc = f"p.{c.page_label or c.page_start}"
        # 문서명을 앞에 붙인다. 절 경로만으론 어느 설비·차종 매뉴얼인지 몰라 "고속차량 출입문"을 못 잇거나
        # 다른 차종 질문("자기부상열차")에 일반 열차 절차로 답한다
        doc = c.doc_id.replace("_", " ") if c.doc_type == "manual" else ""
        head = f"[{i}] {doc + ' > ' if doc else ''}{c.section_path or c.section_title or '(섹션 미상)'} ({loc}, {c.org})"
        parts.append(f"{head}\n{c.text}")
    return "\n\n".join(parts)


# 근거 선택이 근거를 골랐는데 NOT_FOUND로 답했을 때 한 번 더 묻는다 (chat._retry)
RETRY_PROMPT = (
    "근거를 다시 확인하십시오. 근거 중 질문 상황(같은 설비·증상)의 조치가 있으면 규칙대로 단계와 [n] 인용을 붙여 답하고, "
    f'정말 없을 때만 "{NOT_FOUND}"로 답하십시오.'
)


def build_user_prompt(question: str, chunks: list[Chunk]) -> str:
    return f"<근거>\n{format_context(chunks)}\n</근거>\n\n질문: {question}"


# route(kind="report") — "보고서 작성해줘". NOT_FOUND 계약은 SYSTEM_PROMPT와 같다.
# 모델은 제목·발생 개요·조치 현황만 쓰고, '3. 매뉴얼상 조치 기준'은 시스템이 근거 원문으로 붙인다(manual_section).
# 7b가 절차를 요약하면 하위 항목을 빠뜨리거나 지어내서, 안전 절차는 원문을 그대로 싣는다.
# 답변이 코레일 양식(app/templates/report_template.docx)의 본문 자리에 들어간다 (report.save_report).
# 결재란·보고일시는 양식과 서버가 채우고, 질문 끝에 "작성 시점"을 붙여 준다(chat.prepare). 모델은 오늘 날짜를 모른다.
# 양식별 본문 골격. 모델은 이 골격만 쓰고, 다음 번호의 '매뉴얼상 조치 기준'은 시스템이 붙인다(manual_section).
# 각 양식의 머리(결재란·작성일시 등)는 docx 양식이 채운다 (report.save_report).
FORMS = {
    "F01": ("장애보고서", """# (사건이 드러나는 제목, 예: 열차 운행 중 사상 사고 발생 보고)
## 1. 발생 개요
- 일시:
- 장소:
- 내용:
- 피해:
## 2. 조치 현황"""),
    "F02": ("사고경위서", """# (사고가 드러나는 제목, 예: 승강장 안전문 끼임 사고 경위)
## 1. 사고 개요
- 일시:
- 장소:
- 열차/설비:
- 인명피해:
- 재산피해:
## 2. 사고 경위
- (시간순으로 한 줄씩) YYYY. MM. DD. HH:MM경 — 있었던 일
## 3. 육하원칙 정리
- 누가:
- 언제:
- 어디서:
- 무엇을:
- 어떻게:
- 왜:"""),
    "F03": ("일일점검일지", """# (점검 대상이 드러나는 제목, 예: KH-300형 일상점검 결과)
## 1. 점검 결과
- 점검 대상:
- 점검 일시:
- 종합 판정:
- (사용자가 말한 점검 항목과 결과를 한 줄씩. 예: 제동 시험 정상)
## 2. 이상 항목
- (이상 항목과 처리 내용. 없으면 "이상 없음")"""),
    "F04": ("선로작업계획서", """# (작업이 드러나는 제목, 예: 분기기 정비 선로작업 계획)
## 1. 작업 개요
- 작업명:
- 작업 일시:
- 작업 구간:
- 차단 시간:
- 작업책임자:
- 작업 인원:
## 2. 안전대책
## 3. 열차감시원
- 배치 인원·위치:"""),
    "F05": ("교대인수인계서", """# (예: 교대 인수인계 — 근무 구간·설비)
## 1. 인계 사항
## 2. 진행 중 조치
## 3. 주의 사항"""),
    # 사고·장애가 아닌 요약·검토 보고서. 사용자 진술이 아니라 <근거> 문서(올린 자료 등)를 정리한다 (GENERAL_REPORT_PROMPT)
    "F00": ("검토보고서", """# (주제가 드러나는 제목, 예: ○○공사 계약 특수조건 검토)
## 1. 개요
## 2. 주요 내용
## 3. 검토 의견"""),
}


def form_heading_no(form: str | None) -> int:
    """'매뉴얼상 조치 기준'의 번호 = 양식 골격의 ## 제목 수 + 1"""
    return FORMS.get(form or "F01", FORMS["F01"])[1].count("\n## ") + 1


GENERAL_REPORT_PROMPT = f"""당신은 직원이 상부에 올릴 요약·검토 보고서의 본문을 <근거> 문서로 작성합니다.
결재란·보고일시 등 머리 부분은 시스템이 채우므로 쓰지 않습니다.

규칙:
1. <근거>에 있는 내용만 씁니다. 금액·기간·비율·조항 번호는 원문 그대로 옮기고, 각 줄 끝에 근거 번호 [1], [2]를 붙입니다.
2. <근거>가 요청한 주제와 관련이 없으면 "{NOT_FOUND}"라는 문장으로 시작하고, 어떤 자료인지 알려 달라고 한 줄 안내합니다.
3. '검토 의견'에는 근거에서 바로 확인되는 유의점만 쓰고, 근거로 판단할 수 없는 것은 "확인 필요"로 씁니다.
4. 다음 Markdown 형식만 씁니다.
{FORMS["F00"][1]}
5. 한국어 개조식(~함)으로 씁니다."""


def report_prompt(form: str | None = None) -> str:
    """route(kind="report") — "보고서 작성해줘". NOT_FOUND 계약은 SYSTEM_PROMPT와 같다.
    모델은 양식 골격(제목·개요 등)만 쓰고, '매뉴얼상 조치 기준'은 시스템이 근거 원문으로 붙인다(manual_section).
    7b가 절차를 요약하면 하위 항목을 빠뜨리거나 지어내서, 안전 절차는 원문을 그대로 싣는다.
    머리 부분은 양식(Data/raw/synthetic/forms)과 서버가 채우고, 질문 끝에 "작성 시점"을 붙여 준다(chat.prepare)."""
    if form == "F00":
        return GENERAL_REPORT_PROMPT
    name, skeleton = FORMS.get(form or "F01", FORMS["F01"])
    return f"""당신은 한국철도공사 직원이 상부에 올릴 {name}의 본문을 작성합니다.
결재란·작성일시 등 머리 부분과 '{form_heading_no(form)}. 매뉴얼상 조치 기준'은 시스템이 채우므로 쓰지 않습니다.

규칙:
1. 사용자가 말한 사실만 씁니다. <근거>의 매뉴얼 내용을 사실·경위·조치·안전대책 칸에 옮기지 않습니다.
   - 사용자가 말하지 않은 항목(장소, 열차번호, 인적 사항, 인원, 피해, 원인, 판정 등)은 "확인 필요"라고 적습니다. "없음"도 사용자가 말했을 때만 씁니다.
   - 조치·경위는 사용자가 했다고 말한 행동을 사용자 표현 그대로 한 줄씩 옮깁니다. 예: "수동 전환 후 운행 재개함" → "- 수동 전환 후 운행 재개함"
   - 말한 조치가 없으면 "- 조치 내용 확인 필요(작성자 기입)"라고 씁니다. 매뉴얼 절차를 이미 했다고 쓰지 않습니다.
2. 날짜·시각은 질문 끝의 "작성 시점"을 기준으로 계산해 "YYYY. MM. DD. HH:MM경" 형식으로 씁니다. "오늘"은 작성 시점의 날짜이며 다른 연도를 쓰지 않습니다. 사용자가 말하지 않은 날짜·시각은 쓰지 않습니다.
3. <근거>가 사용자가 말한 상황과 관련이 없으면 "{NOT_FOUND}"라는 문장으로 시작하고, 어떤 상황의 문서인지 알려 달라고 한 줄 안내합니다.
4. 다음 Markdown 형식만 씁니다. 이 형식의 ## 제목만 이 순서대로 쓰고, 다른 ## 제목(작업 절차, 조치 등)을 덧붙이지 않습니다.
{skeleton}
5. 한국어 개조식(~함)으로 씁니다. 근거 번호([1] 등)와 주의 문구는 쓰지 않습니다."""


REPORT_PROMPT = report_prompt("F01")

# 교대 인수인계서(F05) — 근무 중 질문·답변 목록을 요약한다 (POST /handover)
HANDOVER_PROMPT = """당신은 철도 현장 직원의 교대 인수인계서 본문을 작성합니다.
아래 근무 중 질문·답변 기록만 사용해 다음 Markdown 형식으로 씁니다. 기록에 없는 사실은 쓰지 않습니다.
## 1. 인계 사항
## 2. 진행 중 조치
## 3. 주의 사항
- 답변은 챗봇이 안내한 매뉴얼 절차이지 실제로 한 조치가 아닙니다. 안내받은 절차를 했다고 쓰지 않습니다.
- 인계 사항: 질문마다 설비·상황을 한 줄로 씁니다. 형식: "- (설비·상황) 문의, 매뉴얼 조치 절차 안내받음"
- 진행 중 조치: 인계자 메모에 적힌 상황만 씁니다. 메모가 없으면 "- 없음".
- 주의 사항: 답변·메모에 있는 경고(※ 경고, 주의)만 짧게 옮깁니다. 없으면 "- 없음".
- 각 항목은 "- "로 시작하는 개조식(~함) 한 줄입니다.
- 근거 번호([1] 등)는 쓰지 않습니다. 한국어로 씁니다."""


def doc_loc(source_file: str, page_label: str | None, page_start: int) -> str:
    """출처 위치 표시. PDF는 쪽(p.2-23), Markdown 매뉴얼·표는 문서 코드(M03)나 파일명 (page_start가 장 번호·0이라 쪽으로 쓰면 틀린다)."""
    if source_file.lower().endswith(".pdf"):
        return f"p.{page_label or page_start}"
    stem = source_file.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    return stem.split("_")[0] if re.match(r"[A-Z]\d+_", stem) else stem


def manual_section(chunks: list[Chunk], no: int = 3) -> str:
    """보고서의 '3. 매뉴얼상 조치 기준' — 근거 원문을 그대로 싣는다. [n]은 근거 번호(출처 카드와 연결).
    한 섹션이 여러 청크로 뽑히면 제목은 한 번, 번호는 [1][4]처럼 모으고 청크 겹침 줄은 한 번만 싣는다."""
    groups: dict[tuple, list] = {}
    for i, c in enumerate(chunks, 1):
        groups.setdefault((c.source_file, c.section_no, c.section_title), []).append((i, c))
    parts = [f"## {no}. 매뉴얼상 조치 기준"]
    for items in groups.values():
        c = items[0][1]
        title = " ".join(x for x in (c.section_no, c.section_title) if x) or "(섹션 미상)"
        refs = "".join(f"[{i}]" for i, _ in items)
        parts.append(f"### {title} ({doc_loc(c.source_file, c.page_label, c.page_start)}) {refs}")
        seen = set()
        for _, ch in items:
            for line in ch.text.splitlines():
                line = line.strip()
                if not line or line in seen:
                    continue
                seen.add(line)
                if re.match(r"^\(\d+\)", line):  # (1) 급보 책임자 → 굵게
                    line = f"**{line}**"
                elif re.fullmatch(r"\[\d+(?:\.\d+)+\s[^\]]+\]", line):  # 합쳐진 소절 제목 [2.1.3 조치 절차] → 굵게
                    line = f"**{line[1:-1]}**"
                parts.append(line)
    return "\n".join(parts)


# 보고서 사실 확인 (chat이 보고서 답변에 적용). 7b는 규칙 1이 있어도 매뉴얼 절차를 '조치 현황'에 옮기거나
# "피해: 없음", "작업 인원: 6명"을 지어낸다(측정 8건 중 7건). 모델이 쓴 부분(매뉴얼상 조치 기준 앞)의 줄·구절마다
# 낱말·숫자·시각이 사용자 진술에 있는지 보고, 없으면 양식 칸은 "확인 필요"로 바꾸고 그 밖의 줄은 뺀다.
# 양식 골격에 없는 ## 제목(작업 절차 등)은 내용째 뺀다.
# ponytail: 낱말 겹침 휴리스틱. 다른 말로 한 사실("정상"→"양호")도 "확인 필요"가 된다(안전한 쪽). 넘어설 땐 LLM 필드 추출(JSON)로
_FIELD_RE = re.compile(r"^(\s*[-*]\s*)([^\s:：\d][^:：\n]{0,19}?)\s*[:：]\s*(.*)$")
_DATE_RE = re.compile(r"\d{4}\s*\.\s*\d{1,2}\s*\.\s*\d{1,2}\s*\.?|\([월화수목금토일]\)")
_HM_RE = re.compile(r"(\d{1,2}):(\d{2})")
_YMD_RE = re.compile(r"(\d{4})\s*\.\s*(\d{1,2})\s*\.\s*(\d{1,2})")
_USER_TIME_RE = re.compile(r"(오후\s*)?(\d{1,2})\s*(?:시|:)\s*(?:(\d{1,2})\s*분?)?")
_KEEP_RE = re.compile(r"^(?:확인 필요|조치 내용 확인 필요|해당 없음)")
_ENDING_RE = re.compile(r"(?:하였|되었|했|됐|하여|되어|하고)?(?:습니다|었음|였음|였다|었다|음|다|함|됨|임)$")
_JOSA_RE = re.compile(r"(?:에서|에게|으로|을|를|은|는|에|의|와|과|도|가|이)$")
_CLAUSE_RE = re.compile(r"\s*(?:,|;|—)\s*|\s+(?:및|후에?|하고)\s+")
_MANUAL_HEAD_RE = re.compile(r"^## \d+\. 매뉴얼상 조치 기준", re.M)
_NEUTRAL = {"발생", "실시", "완료", "확인", "조치", "사고", "장애", "고장", "시행", "진행", "상황", "내용", "경우", "현재", "문의", "안내", "안내받"}


def _words(text: str) -> list[str]:
    out = []
    for w in re.findall(r"[가-힣]+|[A-Za-z]+", text):
        if len(w) >= 3:
            w = _ENDING_RE.sub("", w) or w
        if len(w) >= 3:
            w = _JOSA_RE.sub("", w) or w
        out.append(w)
    return out


def _times(text: str) -> set[tuple[int, int]]:
    out = set()
    for pm, h, m in _USER_TIME_RE.findall(text):
        h, m = int(h), int(m or 0)
        out |= {(h, m), (h + 12, m)} if pm or h < 12 else {(h, m)}
    return out


def _norm_head(h: str) -> str:
    return re.sub(r"[\d.\s]", "", h)


def ground_report(answer: str, statement: str, form: str | None = None) -> str:
    """보고서 답변에서 사용자 진술(statement: 이번 질문 + 주제가 된 앞 질문)에 없는 사실을 걷어낸다."""
    if answer.lstrip().startswith(NOT_FOUND):
        return answer
    m = _MANUAL_HEAD_RE.search(answer)
    head, tail = (answer[: m.start()], answer[m.start():]) if m else (answer, "")
    skeleton = FORMS.get(form or "F01", FORMS["F01"])[1]
    uw = set(_words(statement))
    ub = {w[i:i + 2] for w in uw for i in range(len(w) - 1)}
    nums = {int(n) for n in re.findall(r"\d+", statement)}
    times = _times(statement)

    today = datetime.now().date()

    def date_ok(y: str, mo: str, d: str) -> bool:
        # 날짜는 모델이 작성 시점("오늘"·"내일")으로 계산한다. 그 근처가 아니면 사용자가 "7월 8일"처럼 말했어야 한다("7/8호차"→7월 8일 오독)
        try:
            near = abs((datetime(int(y), int(mo), int(d)).date() - today).days) <= 1
        except ValueError:
            return False
        return near or bool(re.search(rf"{int(mo)}\s*월\s*{int(d)}\s*일", statement))

    def grounded(clause: str) -> bool:
        if any((int(h), int(mm)) not in times for h, mm in _HM_RE.findall(clause)):
            return False
        if not all(date_ok(*ymd) for ymd in _YMD_RE.findall(clause)):
            return False
        rest = _HM_RE.sub(" ", _DATE_RE.sub(" ", clause))
        if any(int(n) not in nums for n in re.findall(r"\d+", rest)):
            return False
        words = [w for w in _words(rest) if len(w) > 1 and w not in _NEUTRAL]

        def ok(w: str) -> bool:
            bg = {w[i:i + 2] for i in range(len(w) - 1)}
            return any(w in u for u in uw) or len(bg & ub) * 2 >= len(bg)

        hits = [ok(w) for w in words]
        # 낱말 절반 이상이 진술에 있고, 마지막 낱말(서술의 중심: "…근무 직원", "…즉시 정차")도 있어야 한다
        return not hits or (hits[-1] and sum(hits) * 2 >= len(hits))

    allowed = {_norm_head(h) for h in re.findall(r"^##\s+(.+)$", skeleton, re.M)}
    keys = {k.strip() for k in re.findall(r"^-\s*([^:\n(]+):", skeleton, re.M)}
    out, skip, filled = [], False, True
    for line in head.rstrip().splitlines():
        if line.startswith("## "):
            if not filled:
                out.append("- 확인 필요(작성자 기입)")
            skip = _norm_head(line[3:]) not in allowed
            filled = skip
            if not skip:
                out.append(line)
            continue
        if skip or not line.strip():
            continue
        if line.startswith("# "):
            out.append(line)
            continue
        f = _FIELD_RE.match(line)
        bullet = f[1] if f else re.match(r"^\s*(?:[-*]|\d+[.)])?\s*", line)[0]
        value = f[3] if f else line[len(bullet):]
        clauses = [c for c in _CLAUSE_RE.split(value) if c.strip()]
        if _KEEP_RE.match(value.strip()) or not clauses:
            kept = [value]
        else:
            # 양식에 없는 칸("- SIV: 기동 정상")은 칸 이름까지 진술에 있어야 한다
            kept = [c for c in clauses if grounded(c if not f or f[2].strip() in keys else f"{f[2]} {c}")]
            if len(kept) == len(clauses):
                kept = [value]
            else:  # 일부만 남으면 날짜·시각만 남은 구절("07:50경 — (지어낸 일)"의 앞부분)은 버린다
                kept = [c for c in kept if [w for w in _words(_HM_RE.sub(" ", _DATE_RE.sub(" ", c))) if len(w) > 1]]
        if f and (kept or f[2].strip() in keys):  # 양식 칸은 남기고 "확인 필요"로
            out.append(f"{bullet}{f[2]}: {', '.join(kept) or '확인 필요'}")
        elif kept and bullet + ", ".join(kept) not in out:
            out.append(bullet + ", ".join(kept))
        else:
            continue
        filled = True
    if not filled:
        out.append("- 확인 필요(작성자 기입)")
    return "\n".join(out) + ("\n\n" + tail if tail else "")

# 보고서 검색어 재작성 (chat._report_keywords). 구어 진술을 매뉴얼 섹션 제목에 쓰이는 용어로 바꾼다.
REPORT_SEARCH_PROMPT = """사용자가 말한 철도 현장 상황을 철도 비상 조치 매뉴얼 검색어로 바꿉니다.
- 매뉴얼 용어를 씁니다. 예: 사람이 치이거나 뛰어들어 다치거나 숨짐 → 사상 사고, 불이 남 → 열차 화재, 바퀴가 선로를 벗어남 → 탈선, 전기가 끊김 → 단전, 정전
- 설비 이름과 고장 증상(전환 불능, 개폐 불능, 갇힘, 절손, 단선 등)은 그대로 남깁니다. "장애"·"고장"으로 뭉뚱그리지 않습니다.
- 장소·상황(운행 중, 터널, 승강장, 역 구내 등)은 남기고 역 이름·번호·날짜·시각·이미 한 조치·감정 표현은 뺍니다.
- 문장이 아니라 검색어 한 줄만 답합니다. 예: 열차 운행 중 사상 사고 조치 / 선로전환기 전환 불능 조치 / 승강기 갇힘 구출"""


def now_label(now: datetime | None = None) -> str:
    """보고일시이자 보고서 질문에 붙이는 작성 시점. 모델은 오늘 날짜를 몰라 연도를 지어낸다(2023년 등)."""
    now = now or datetime.now()
    return f"{now:%Y. %m. %d.}({'월화수목금토일'[now.weekday()]}) {now:%H:%M}"
