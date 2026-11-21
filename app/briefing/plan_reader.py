"""작업계획서 읽기. 스캔 PDF·사진은 로컬 비전 모델(Ollama VLM)로, hwpx·텍스트는 텍스트 LLM으로 같은 스키마에 채운다.

양식: '(궤도나 그 밖의 관련 설비 보수·점검) 작업계획서' — ①관리번호 … ⑪위험요인에 대한 안전조치방법(그 밖의 안전조치에
'위험성 평가 : 공통-1,2,3 …'), ⑬확인 및 전달사항, ⑭~⑲ 서명란. 계획서 1건이 1~2쪽, PDF 한 파일에 여러 건이 이어진다.
쪽마다 같은 스키마로 읽고, 관리번호가 새로 나오는 쪽에서 다음 건을 시작한다.
결과는 초안이다 — 화면에서 사람이 고친 뒤 검토로 넘긴다(OCR 오류가 교육 자료에 그대로 들어가지 않게).
"""

import base64
import json
import logging
import re
import zipfile
from io import BytesIO

from app.briefing.risk_table import parse_codes
from app.config import get_settings
from app.schemas import PlanHazard, WorkPlan

log = logging.getLogger(__name__)

PAGE_PROMPT = """이 이미지는 코레일 건축사업소의 '작업계획서' 스캔 한 쪽입니다. 인쇄된 글자를 그대로 옮겨 JSON으로만 답하세요.
- 칸에 적힌 글자를 고치거나 요약하지 말고 그대로 옮깁니다. 이 쪽에 없는 칸은 빈 문자열·빈 목록으로 둡니다.
- header: 이 쪽 맨 위에 '작업계획서' 제목과 ①관리번호 칸이 인쇄돼 있으면 true. 앞 쪽의 표가 이어지는 쪽(제목 없이 ⑪ 등으로 시작)이면 false
- no: ①관리번호 칸의 글자 그대로 (예: "부산건축사업소-2026-11-02-01호", "2026-11-02-02호"). header가 false면 빈 문자열
- site: ③작업장소, supervisor: ④관리감독자 직위와 성명
- tasks: ⑤작업명의 작업 항목들 (번호·*표 항목 하나씩)
- amount: ⑥작업량, date: ⑦작업일시, workers: ⑧작업인원 (직책·인원·담당업무 요약)
- steps: ⑨'작업순서' 아래 줄들 (한 줄씩), methods: ⑨'작업방법' 아래 줄들
- hazards: ⑪표의 각 줄 {phase: 작업 전/작업 중/작업 후, hazard: 위험요인, measure: 안전조치방법}
- risk_text: '그 밖의 안전조치' 칸의 '위험성 평가 :' 뒤 글자 전부 (예: 공통-1,2,3,4,5,8,10,11 사무-1,3 건축-1,3). 숫자와 쉼표를 정확히 옮기세요.
- rules: '작업안전수칙 :' 뒤 항목들
- notes: ⑬확인 및 전달사항 (손글씨면 읽을 수 있는 만큼)
- 서명·교육확인 서명란(⑭~⑲)과 전화번호는 옮기지 않습니다."""

TEXT_PROMPT = PAGE_PROMPT.replace("이 이미지는 코레일 건축사업소의 '작업계획서' 스캔 한 쪽입니다. 인쇄된 글자를",
                                  "아래 글은 코레일 건축사업소의 '작업계획서' 내용입니다. 적힌 글자를")

_STR = {"type": "string"}
_LIST = {"type": "array", "items": _STR}
SCHEMA = {
    "type": "object",
    "properties": {
        "header": {"type": "boolean"}, "no": _STR, "site": _STR, "supervisor": _STR, "tasks": _LIST, "amount": _STR, "date": _STR,
        "workers": _STR, "steps": _LIST, "methods": _LIST,
        "hazards": {"type": "array", "items": {
            "type": "object",
            "properties": {"phase": _STR, "hazard": _STR, "measure": _STR},
            "required": ["phase", "hazard", "measure"],
        }},
        "risk_text": _STR, "rules": _LIST, "notes": _STR,
    },
    "required": ["header", "no", "tasks", "steps", "methods", "hazards", "risk_text"],
}
LIST_FIELDS = ("tasks", "steps", "methods", "rules")
STR_FIELDS = ("no", "site", "supervisor", "amount", "date", "workers", "notes")
PAGE_DPI = 150  # 7b VLM이 A4 한 쪽의 작은 글자를 읽을 수 있는 최소 해상도 (더 높이면 토큰만 늘어남)
RISK_LINE_RE = re.compile(r"위험성\s*평가\s*[:：]?\s*(.+)", re.S)
RULES_SPLIT_RE = re.compile(r"작업\s*안전\s*수칙\s*[:：]?")
# 계속 쪽(표가 이어지는 쪽)에서 받는 칸. 머리 칸(관리번호·작업명 등)은 모델이 앞 건 내용을 지어내 넣는 일이 있어 버린다
CONT_FIELDS = ("hazards", "risk_text", "rules", "notes")


def _parse(raw: str) -> dict:
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except ValueError:
        m = re.search(r"\{.*\}", raw, re.S)
        if m:
            try:
                return json.loads(m[0])
            except ValueError:
                pass
    log.warning("작업계획서 JSON 파싱 실패: %r", raw[:200])
    return {}


def _clean_list(v) -> list[str]:
    return [str(x).strip() for x in (v or []) if str(x).strip()]


def page_to_partial(data: dict) -> WorkPlan:
    risk = str(data.get("risk_text") or "").strip()
    m = RISK_LINE_RE.search(risk)
    risk = m[1].strip() if m else risk
    # 모델이 '통행, 정리정돈, …'을 한 항목으로 주는 일이 있어 쉼표로도 나눈다
    rules = [x.strip() for r in _clean_list(data.get("rules")) for x in re.split(r"[,，]", r) if x.strip()]
    risk, *rest = RULES_SPLIT_RE.split(risk, maxsplit=1)  # 위험성 평가 칸에 작업안전수칙 줄까지 붙여 읽은 경우
    tail = rest[0].strip() if rest else ""
    if tail and not rules:
        rules = [x.strip() for x in re.split(r"[,，\n]", tail) if x.strip()]
    data = {**data, "rules": rules}
    return WorkPlan(
        **{k: str(data.get(k) or "").strip() for k in STR_FIELDS},
        **{k: _clean_list(data.get(k)) for k in LIST_FIELDS},
        hazards=[
            PlanHazard(**{k: str(h.get(k) or "").strip() for k in ("phase", "hazard", "measure")})
            for h in data.get("hazards") or [] if isinstance(h, dict) and (h.get("hazard") or h.get("measure"))
        ],
        risk_text=" ".join(risk.split()),
    )


def is_header(data: dict) -> bool:
    """제목·관리번호가 있는 첫 쪽인가. 모델이 header를 안 주면 관리번호 유무로 본다."""
    h = data.get("header")
    return bool(h) if isinstance(h, bool) else bool(str(data.get("no") or "").strip())


def merge_pages(parts: list[tuple]) -> list[WorkPlan]:
    """쪽별 결과를 계획서 단위로 합친다. parts: (쪽, WorkPlan[, 첫 쪽 여부]).
    첫 쪽이면 새 계획서, 계속 쪽이면 앞 건에 위험요인·위험성평가·수칙·전달사항만 붙인다."""
    plans: list[WorkPlan] = []
    for part in parts:
        page, p = part[0], part[1]
        header = part[2] if len(part) > 2 else bool(p.no)
        if not plans or (header and (p.no or p.tasks) and not (p.no and p.no == plans[-1].no)):
            p.pages = [page]
            plans.append(p)
            continue
        cur = plans[-1]
        cur.pages.append(page)
        fields = (STR_FIELDS + LIST_FIELDS) if header else CONT_FIELDS
        for k in STR_FIELDS:
            if k in fields and not getattr(cur, k) and getattr(p, k):
                setattr(cur, k, getattr(p, k))
        for k in LIST_FIELDS:
            if k in fields:
                getattr(cur, k).extend(x for x in getattr(p, k) if x not in getattr(cur, k))
        cur.hazards.extend(p.hazards)
        if p.risk_text:
            cur.risk_text = f"{cur.risk_text} {p.risk_text}".strip()
    for plan in plans:
        plan.risk_codes = parse_codes(plan.risk_text)
    return plans


def pdf_pages(data: bytes, dpi: int = PAGE_DPI) -> list[bytes]:
    import pymupdf

    with pymupdf.open(stream=data, filetype="pdf") as doc:
        return [p.get_pixmap(dpi=dpi).tobytes("png") for p in doc]


def _vlm_page(client, png: bytes, model: str | None = None) -> dict:
    s = get_settings()
    model = model or s.briefing_vlm_model
    res = client.chat(
        model=model,
        messages=[{"role": "user", "content": PAGE_PROMPT, "images": [base64.b64encode(png).decode()]}],
        format=SCHEMA,
        options={"temperature": 0, "num_ctx": 8192},
        think=False if model.startswith(("qwen3", "gemma4")) else None,  # 생각 토큰을 끄지 않으면 쪽마다 수 분
        keep_alive=s.keep_alive,
    )
    return _parse(res.message.content or "")


def read_images(client, pngs: list[bytes], model: str | None = None) -> list[WorkPlan]:
    parts = []
    for i, png in enumerate(pngs, 1):
        try:
            data = _vlm_page(client, png, model)
            parts.append((i, page_to_partial(data), is_header(data)))
        except Exception as e:  # noqa: BLE001 — 한 쪽 실패로 전체를 버리지 않는다
            log.warning("작업계획서 %d쪽 OCR 실패: %s", i, e)
    return merge_pages(parts)


def hwpx_text(data: bytes) -> str:
    with zipfile.ZipFile(BytesIO(data)) as z:
        xml = "".join(z.read(n).decode("utf-8") for n in sorted(z.namelist()) if re.fullmatch(r"Contents/section\d+\.xml", n))
    paras = re.findall(r"<hp:p[ >].*?</hp:p>", xml, re.S)
    return "\n".join(t for p in paras if (t := "".join(re.findall(r"<hp:t>([^<]*)</hp:t>", p)).strip()))


def read_text(llm, text: str) -> list[WorkPlan]:
    raw = llm.chat([{"role": "system", "content": TEXT_PROMPT}, {"role": "user", "content": text[:12000]}], format=SCHEMA)
    return merge_pages([(1, page_to_partial(_parse(raw)))])


def read_file(name: str, data: bytes, client, llm) -> list[WorkPlan]:
    """업로드 파일 → 계획서 초안 목록. PDF는 글자가 있으면 텍스트로, 스캔본이면 VLM으로 읽는다."""
    ext = name.rsplit(".", 1)[-1].lower()
    if ext == "pdf":
        import pymupdf

        with pymupdf.open(stream=data, filetype="pdf") as doc:
            text = "\n".join(p.get_text() for p in doc)
        if len(text.strip()) > 200:
            return read_text(llm, text)
        return read_images(client, pdf_pages(data))
    if ext in ("png", "jpg", "jpeg"):
        return read_images(client, [data])
    if ext == "hwpx":
        return read_text(llm, hwpx_text(data))
    if ext == "hwp":
        import tempfile
        from pathlib import Path

        from app.briefing.hwp_text import hwp_text

        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "plan.hwp"
            p.write_bytes(data)
            return read_text(llm, hwp_text(p))
    return read_text(llm, data.decode("utf-8", errors="ignore"))
