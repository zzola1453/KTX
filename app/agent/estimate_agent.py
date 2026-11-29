"""견적 검토 에이전트 (시제품): 검토 결과(estimate.review)를 받아 '적정'이 아닌 항목의 원인을 도구로 조사한다.

    판정이 끝난 검토 결과 → [LLM이 도구 선택 → 도구 실행 → 관찰] × 최대 MAX_STEPS
                         → 빠진 조사 자동 보충 → LLM이 항목별 원인 설명 → 숫자 검증 → 저장

원칙
- 금액·비율은 전부 도구(코드)가 계산한다. 최종 설명에 관찰에 없는 숫자가 나오면 그 줄을 버리고 코드가 만든 문장으로 대신한다.
- LLM은 도구 이름을 JSON 스키마의 enum 안에서만 고른다(selector.py와 같은 방식, 7b에서도 형식이 안정적).
- 물량·작업 범위처럼 자료로 알 수 없는 것은 ask_user로 '업체 확인 요청 사항'에 남긴다(대화를 멈추지 않음).
- LLM이 형식을 깨거나 일찍 끝내도 의심 항목마다 최소 조사(breakdown/alternatives)는 코드가 채운다(fail-open).
"""

import json
import logging
import re
from collections.abc import Iterator
from datetime import datetime

from app.services import estimate as est

log = logging.getLogger(__name__)

MAX_STEPS = 8
WEAK_MATCH = {"유사도", "LLM", "실패"}
TOOLS = ("breakdown", "alternatives", "vendor_history", "search_manual", "ask_user", "finish")
ITEM_TOOLS = ("breakdown", "alternatives", "vendor_history", "ask_user")
QUERY_TOOLS = ("search_manual", "ask_user")
TOOL_LABEL = {
    "breakdown": "단가 분해", "alternatives": "다른 공종 후보", "vendor_history": "업체 이력",
    "search_manual": "매뉴얼 검색", "ask_user": "업체 확인 질문", "finish": "조사 종료",
}
ACTION_SCHEMA = {
    "type": "object",
    "properties": {
        "tool": {"type": "string", "enum": list(TOOLS)},
        "item": {"type": "integer", "minimum": 1},
        "query": {"type": "string", "minLength": 1},
    },
    "required": ["tool"],
    "anyOf": [
        {
            "properties": {"tool": {"enum": ["breakdown", "alternatives", "vendor_history"]}},
            "required": ["item"],
        },
        {
            "properties": {"tool": {"enum": ["search_manual"]}},
            "required": ["query"],
        },
        {
            "properties": {"tool": {"enum": ["ask_user"]}},
            "required": ["item", "query"],
        },
        {"properties": {"tool": {"enum": ["finish"]}}},
    ],
}

SYSTEM = """너는 철도 시설 공사 견적 검토를 돕는 분석가다. 항목별 판정(과다·과소·물량 확인 필요·매칭 실패)은 이미 코드가 표준품셈으로 계산했다.
너의 일은 판정이 '적정'이 아닌 항목마다 왜 그런지 도구로 조사하는 것이다. 한 번에 도구 하나를 JSON으로 고른다.

도구
- breakdown(item): 업체 단가와 품셈 단가를 재료비·노무비·경비로 비교하고 산출 근거를 본다. 의심 항목마다 먼저 쓴다.
- alternatives(item): 매칭 방법이 '유사도'·'LLM'·'실패'인 항목에서 다른 품셈 공종 후보와 그 공종일 때의 판정을 본다.
- vendor_history(item): 이 업체와 다른 업체가 같은 공종을 과거에 어떻게 견적했는지 본다.
- search_manual(query): 사내 매뉴얼에서 작업 조건(야간·차단 작업, 안전 인원 등) 근거를 찾는다.
- ask_user(item, query): 물량·작업 범위처럼 자료로 확인할 수 없는 것을 업체에 물을 질문으로 남긴다.
- finish: 조사가 충분하면 끝낸다.

규칙: item은 1부터 시작하는 항목 번호(#)다. breakdown·alternatives·vendor_history·ask_user에는 조사 대상 항목의 item을 반드시 넣고, search_manual·ask_user에는 query를 반드시 넣는다. 같은 도구를 같은 항목에 두 번 쓰지 않는다. 금액을 직접 계산하지 않는다."""

FINAL_PROMPT = """위 조사 결과만 근거로, 판정이 '적정'이 아닌 항목마다 원인과 조치를 한 줄씩 쓰세요.
형식: - #번호 항목명: 판정과 품셈 대비 비율, 가장 유력한 원인 하나 → 조치(업체에 요청할 것)
예: - #번호 항목명: 품셈 대비 +X.X% 과다, 단위당 초과액이 품셈 노무비의 N%라 인력·노임을 높게 잡았을 가능성 → 투입 인원·노임 산출 근거 요청
규칙
1. 금액·비율 숫자는 조사 결과에 나온 값을 그대로만 쓴다. 새로 계산하거나 반올림하지 않는다.
2. 다른 공종 후보에서 판정이 '적정'으로 바뀌는 공종이 있으면 그 사실을 쓴다. 업체 이력이 있으면 함께 쓴다.
3. 조사 결과로 알 수 없는 원인은 지어내지 말고 "확인 필요"라고 쓴다.
4. 항목 줄 외의 다른 말은 쓰지 않는다."""

NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
BAD_CHARS = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff\ufffd]|X\.X|N%")  # 7b가 섞는 일본어·한자·깨진 글자, 예시 자리표시자 복사


def won(v) -> str:
    return est.won(v)


def flagged(res: dict) -> list[int]:
    """조사 대상 항목 번호(0부터)."""
    return [i for i, it in enumerate(res["items"]) if it["verdict"] != "적정"]


def required_tool(it: dict) -> str:
    return "breakdown" if it.get("code") else "alternatives"


def action_error(action: dict, item_count: int, targets: list[int]) -> str | None:
    tool = action["tool"]
    if tool in ITEM_TOOLS:
        number = action.get("item")
        allowed = ", ".join(f"#{i + 1}" for i in targets)
        if type(number) is not int or not 1 <= number <= item_count:
            return f"{tool}에는 유효한 item 번호가 필요합니다. 조사 대상 {allowed} 중 하나를 정수로 지정하세요."
        if number - 1 not in targets:
            return f"#{number}은 조사 대상이 아닙니다. 조사 대상 {allowed} 중에서 선택하세요."
    if tool in QUERY_TOOLS:
        query = action.get("query")
        if not isinstance(query, str) or not query.strip():
            return f"{tool}에는 비어 있지 않은 query가 필요합니다."
    return None


class EstimateAgent:
    def __init__(self, llm, retriever=None, max_steps: int = MAX_STEPS):
        self.llm = llm
        self.retriever = retriever
        self.max_steps = max_steps

    # ── 도구 ──────────────────────────────────────────────────────────────
    def _breakdown(self, i: int) -> str:
        it = self.res["items"][i]
        head = f"#{i + 1} {it['name']} ({it.get('spec') or '-'})"
        if not it.get("code"):
            return f"{head}: 품셈 공종을 찾지 못해 분해할 수 없음. alternatives로 후보를 보거나 ask_user로 작업 내용을 물을 것."
        s = self.stds.get(it["code"])
        unit = it.get("std_unit") or ""
        lines = [f"{head} ↔ 품셈 {it['std_name']} [{it['code']}, 매칭: {it['match']}]"]
        if s is not None:
            lines.append(f"품셈 단위당: 재료비 {won(s.material)}원 · 노무비 {won(s.labor)}원 · 경비 {won(s.expense)}원 = {won(s.total)}원/{unit}")
        qty = it.get("qty_used")
        if qty:
            vu = it["amount"] / qty
            diff = vu - it["unit_std"]
            lines.append(f"업체 단위 단가 {won(vu)}원/{unit}, 품셈 대비 {won(diff)}원 ({it['pct']:+.1f}%), 물량 {qty:g}{unit}")
            if it.get("lump"):
                lines.append(f"1식 항목이라 물량 {qty:g}{unit}은 견적서 문구에서 읽은 값(실제 물량 확인 권장)")
            if s is not None and diff > 0:
                if s.labor:
                    lines.append(f"단위당 초과액은 품셈 노무비의 {diff / s.labor * 100:.0f}% (인력·노임을 높게 잡았을 가능성)")
                if s.material:
                    lines.append(f"단위당 초과액은 품셈 재료비의 {diff / s.material * 100:.0f}% (자재 단가·규격 차이 가능성)")
            if s is not None and diff < 0 and vu < s.material:
                lines.append(f"업체 단가가 품셈 재료비({won(s.material)}원)보다도 낮음 → 자재 누락·사급 자재·저가 자재 가능성")
            elif s is not None and diff < 0:
                lines.append(f"단위당 부족액은 품셈 노무비의 {-diff / s.labor * 100:.0f}% (인력 과소 투입·공정 누락 가능성)" if s.labor else "품셈보다 낮음")
        elif it["verdict"] == "물량 확인 필요":
            lines.append(f"1식 {won(it['amount'])}원, 물량 표기 없음. 품셈 단가로 환산하면 약 {it.get('implied_qty')}{unit} 분량."
                         " 실제 물량을 알아야 판정 가능")
        if it.get("detail"):
            lines.append("산출 근거: " + "; ".join(it["detail"]) + f"; 공구손료 노무비×{est.TOOL_RATE * 100:g}% ({it.get('basis') or ''})")
        if it.get("missing"):
            lines.append("단가표에 없는 항목(기준에서 빠짐): " + ", ".join(it["missing"]))
        return "\n".join(lines)

    def _alternatives(self, i: int) -> str:
        it = self.res["items"][i]
        cands = [(sc, s) for sc, s in est.candidates(it, self.stds, k=5) if s.code != it.get("code")][:4]
        lines = [f"#{i + 1} {it['name']} 현재 매칭: {it.get('std_name') or '없음'} ({it['match']})"]
        if not cands:
            return lines[0] + "\n다른 후보 없음"
        qty = it.get("qty") if est._unit(it.get("unit", "")) not in est.LUMP_UNITS else None
        for sc, s in cands:
            q = qty or est.lump_qty(it, s.unit)
            if q and s.total:
                std_amt = s.total * q
                p = (it["amount"] / std_amt - 1) * 100
                tail = f"이 공종이면 기준 {won(std_amt)}원, {p:+.1f}% → {est.judge(p / 100, self.res['tolerance'])}"
            else:
                tail = f"단가 {won(s.total)}원/{s.unit}, 물량을 몰라 판정 불가"
            lines.append(f"- {s.code} {s.name} ({s.spec}, {s.unit}) 유사도 {sc:.2f}: {tail}")
        return "\n".join(lines)

    def _vendor_history(self, i: int) -> str:
        it = self.res["items"][i]
        if not it.get("code"):
            return f"#{i + 1} 공종 매칭이 없어 이력을 볼 수 없음"
        rows = [t for t in est.trends(exclude=self.res["id"], catalog=self.res.get("catalog", "rail"))
                if t["code"] == it["code"]]
        if not rows:
            return f"#{i + 1} {it['std_name']}: 과거 견적 이력 없음"
        mine = [t for t in rows if t["vendor"] == self.res["vendor"]]
        others = [t for t in rows if t["vendor"] != self.res["vendor"]]
        lines = [f"#{i + 1} {it['std_name']} 과거 견적 (품셈 대비 평균):"]
        lines += [f"- 이 업체({t['vendor']}) {t['count']}건 평균 {t['avg_pct']:+.1f}%" for t in mine] or ["- 이 업체 이력 없음"]
        lines += [f"- {t['vendor']} {t['count']}건 평균 {t['avg_pct']:+.1f}%" for t in others]
        return "\n".join(lines)

    def _search_manual(self, query: str) -> str:
        if not query.strip():
            return "검색어가 비어 있음"
        if self.retriever is None:
            return "매뉴얼 검색을 쓸 수 없음(색인 없음)"
        from app.retrieval.router import Route

        try:
            hits = self.retriever.retrieve(query, Route(kind="manual"), top_k=3)
        except Exception as e:  # noqa: BLE001 — Qdrant·Ollama가 없으면 조사만 건너뛴다
            return f"매뉴얼 검색 실패: {e}"
        if not hits:
            return "관련 매뉴얼 없음"
        return "\n".join(
            f"[{c.doc_id} {c.section_no or ''}] {c.section_title or ''}: {re.sub(r'\s+', ' ', c.text)[:240]}" for c, _ in hits
        )

    def _ask_user(self, i: int | None, query: str) -> str:
        q = query.strip()
        if not q:
            return "질문 내용이 비어 있음"
        prefix = f"#{i + 1} {self.res['items'][i]['name']}: " if i is not None else ""
        self.questions.append(prefix + q)
        return f"업체 확인 요청 사항에 추가함: {prefix}{q}"

    # ── 루프 ──────────────────────────────────────────────────────────────
    def _run_tool(self, tool: str, i: int | None, query: str) -> str:
        if tool in ITEM_TOOLS and i is None:
            return f"{tool}에는 item(항목 번호)이 필요함"
        if i is not None and not 0 <= i < len(self.res["items"]):
            return "유효하지 않은 항목 번호"
        if tool == "breakdown":
            return self._breakdown(i)
        if tool == "alternatives":
            return self._alternatives(i)
        if tool == "vendor_history":
            return self._vendor_history(i)
        if tool == "search_manual":
            return self._search_manual(query)
        if tool == "ask_user":
            return self._ask_user(i, query)
        return "알 수 없는 도구"

    def _step(self, tool: str, i: int | None, query: str, auto: bool = False) -> dict:
        obs = self._run_tool(tool, i, query)
        self.done.add((tool, i, query if tool in ("search_manual", "ask_user") else ""))
        self.observations.append(obs)
        ev = {"type": "step", "n": len(self.steps) + 1, "tool": tool, "label": TOOL_LABEL[tool], "item": None if i is None else i + 1,
              "query": query, "observation": obs, "auto": auto}
        self.steps.append({k: ev[k] for k in ("tool", "item", "query", "auto")})
        return ev

    def _overview(self) -> str:
        r, s = self.res, self.res["summary"]
        rows = []
        for i, it in enumerate(r["items"]):
            p = "" if it.get("pct") is None else f" {it['pct']:+.1f}%"
            rows.append(f"#{i + 1} {it['name']} ({it.get('spec') or '-'}) | {won(it['amount'])}원 | {it.get('std_name') or '-'} | "
                        f"매칭 {it['match']} | {it['verdict']}{p}")
        head = f"업체: {r['vendor']} / 건명: {r['title']} / 적정 범위 ±{r['tolerance'] * 100:g}%\n견적 {won(s['amount'])}원"
        if s.get("pct") is not None:
            head += f", 비교 가능 항목 품셈 대비 {s['pct']:+.1f}%"
        targets = ", ".join(f"#{i + 1}" for i in flagged(r))
        return head + "\n항목:\n" + "\n".join(rows) + f"\n조사 대상: {targets}"

    def _decide(self, messages: list[dict]) -> dict | None:
        try:
            a = json.loads(self.llm.chat(messages, format=ACTION_SCHEMA))
        except Exception as e:  # noqa: BLE001
            log.warning("에이전트 도구 선택 실패: %s", e)
            return None
        return a if isinstance(a, dict) and a.get("tool") in TOOLS else None

    def run(self, res: dict) -> Iterator[dict]:
        """이벤트: step(여러 번) → final. 결과는 res['agent']에 넣고 저장한다."""
        self.res = res
        self.stds, _ = est.load_standards(
            res["standard"].get("year"), diesel=res["standard"].get("diesel"), catalog=res.get("catalog", "rail"))
        self.questions: list[str] = []
        self.observations: list[str] = []
        self.steps: list[dict] = []
        self.done: set = set()
        targets = flagged(res)
        if not targets:
            res["agent"] = {"analysis": [], "questions": [], "steps": [], "dropped": [], "note": "모든 항목이 적정 범위 안이라 조사하지 않음",
                            "model": getattr(self.llm, "model", ""), "date": datetime.now().isoformat(timespec="seconds")}
            est.save_review(res)
            yield {"type": "final", **res["agent"]}
            return

        messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": self._overview()}]
        failures = 0
        while len(self.steps) < self.max_steps:
            a = self._decide(messages)
            if a is None:
                failures += 1
                if failures >= 2:
                    break
                continue
            error = action_error(a, len(res["items"]), targets)
            if error:
                failures += 1
                messages.append({"role": "assistant", "content": json.dumps(a, ensure_ascii=False)})
                messages.append({"role": "user", "content": f"도구 호출 형식 오류: {error} 다시 올바른 인자로 선택하세요."})
                if failures >= 2:
                    log.warning("에이전트가 잘못된 도구 인자를 반복 반환해 자동 조사로 전환: %s", error)
                    break
                continue
            failures = 0
            tool = a["tool"]
            raw_query = a.get("query")
            query = raw_query.strip()[:200] if isinstance(raw_query, str) else ""
            if tool == "finish":
                break
            n = a.get("item")
            i = n - 1 if isinstance(n, int) and 1 <= n <= len(res["items"]) else None
            key = (tool, i, query if tool in ("search_manual", "ask_user") else "")
            messages.append({"role": "assistant", "content": json.dumps(a, ensure_ascii=False)})
            if key in self.done:
                messages.append({"role": "user", "content": "관찰: 이미 조사함. 다른 항목·도구를 고르거나 finish."})
                self.steps.append({"tool": tool, "item": n, "query": query, "auto": False, "skipped": True})
                continue
            ev = self._step(tool, i, query)
            messages.append({"role": "user", "content": f"관찰:\n{ev['observation']}"})
            yield ev

        # 빠진 최소 조사를 코드가 채운다: 의심 항목마다 breakdown(매칭 실패면 alternatives), 물량 미상은 업체 질문
        for i in targets:
            it = res["items"][i]
            tool = required_tool(it)
            if (tool, i, "") not in self.done:
                yield self._step(tool, i, "", auto=True)
            if it["match"] in WEAK_MATCH and it.get("code") and ("alternatives", i, "") not in self.done:
                yield self._step("alternatives", i, "", auto=True)
            if it["verdict"] in ("물량 확인 필요", "매칭 실패") and not any(q.startswith(f"#{i + 1} ") for q in self.questions):
                ask = "실제 물량(단위)과 산출 근거" if it["verdict"] == "물량 확인 필요" else "작업 내용과 해당 품셈 공종(또는 산출 근거)"
                yield self._step("ask_user", i, f"{ask} 제출 요청", auto=True)

        analysis, dropped = self._final(messages)
        res["agent"] = {"analysis": analysis, "questions": self.questions, "steps": self.steps, "dropped": dropped,
                        "model": getattr(self.llm, "model", ""), "date": datetime.now().isoformat(timespec="seconds")}
        est.save_review(res)
        yield {"type": "final", **res["agent"]}

    # ── 최종 설명 + 숫자 검증 ─────────────────────────────────────────────
    def _final(self, messages: list[dict]) -> tuple[list[str], list[str]]:
        evidence = "\n\n".join(self.observations)
        prompt = [{"role": "system", "content": SYSTEM},
                  {"role": "user", "content": self._overview() + "\n\n조사 결과:\n" + evidence + "\n\n" + FINAL_PROMPT}]
        try:
            text = self.llm.chat(prompt)
        except Exception as e:  # noqa: BLE001
            log.warning("에이전트 최종 설명 실패: %s", e)
            text = ""
        allowed = allowed_numbers(evidence + "\n" + self._overview(), len(self.res["items"]))
        kept, dropped = [], []
        for ln in (x.strip() for x in text.splitlines()):
            if not re.match(r"[-*•]\s*#?\d+", ln):
                continue
            ln = "- " + re.sub(r"^[-*•]\s*", "", ln)
            (kept if not unverified(ln, allowed) and not BAD_CHARS.search(ln) else dropped).append(ln)
        covered = {int(m[1]) for ln in kept if (m := re.match(r"- #?(\d+)", ln))}
        for i in flagged(self.res):
            if i + 1 not in covered:
                kept.append(self._fallback_line(i))
        kept.sort(key=lambda ln: int(re.match(r"- #?(\d+)", ln)[1]))
        return kept, dropped

    def _fallback_line(self, i: int) -> str:
        """LLM 설명이 없거나 검증에 걸린 항목: 코드가 판정·수치만으로 쓴 문장."""
        it = self.res["items"][i]
        v = it["verdict"]
        if v == "과다":
            why = f"품셈 기준 대비 {it['pct']:+.1f}% 높음 → 단가 산출 근거(투입 인원·자재 단가) 제출 요청"
        elif v == "과소":
            why = f"품셈 기준 대비 {it['pct']:+.1f}% 낮음 → 누락 공정·자재 사급 여부 확인"
        elif v == "물량 확인 필요":
            why = f"1식으로 물량 표기 없음(품셈 단가로 약 {it.get('implied_qty')}{it.get('std_unit') or ''} 분량) → 실제 물량 확인"
        else:
            why = "해당 품셈 공종을 찾지 못함 → 작업 내용·산출 근거 확인"
        return f"- #{i + 1} {it['name']}: {why} (자동)"


def _norm_num(s: str) -> str:
    s = s.replace(",", "")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s


def allowed_numbers(text: str, n_items: int) -> set[str]:
    out = {_norm_num(m) for m in NUM_RE.findall(text)}
    out |= {str(k) for k in range(0, max(10, n_items) + 1)}  # 항목 번호·작은 서수
    return out


def unverified(line: str, allowed: set[str]) -> list[str]:
    """관찰에 없는 숫자 목록. 비어 있으면 통과."""
    return [m for m in NUM_RE.findall(line) if _norm_num(m) not in allowed]
