"""견적 검토: 업체 견적서(xlsx/csv) → 품셈 공종 매칭 → 품셈 기준 금액 → 차이·판정 → 실정보고서 초안.

금액 계산은 전부 코드가 한다. LLM은 견적 항목명이 어느 품셈 공종인지 애매할 때 후보 중 하나를 고르는 데만 쓴다.
기준 자료는 Data/raw 아래 pumsem_<연도>.csv(공종별 노무·재료·경비 품), wages_<연도>.csv(직종별 노임),
materials_<연도>.csv(자재·장비 단가). 해마다 새 연도 파일 세 개를 넣으면 최신 연도를 쓴다(재색인 불필요).
검토 결과는 Data/using/estimates/<id>.json, 항목별 업체/기준 비율은 history.jsonl에 쌓아 업체·공종별 경향과
항목명→공종 매칭 기억(다음 검토에서 같은 항목명이면 같은 공종)에 쓴다.
"""

import io
import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from app.config import get_settings
from app.ingest.error_codes import read_rows

TOOL_RATE = 0.03  # 공구손료: 인력품 노무비의 3% (품셈 일반 기준)
LUMP_UNITS = {"식", "1식", "ls", "l.s", "lot"}
ID_RE = re.compile(r"[0-9a-f]{32}")
QTY_RE = re.compile(r"(?:[LAV]\s*=\s*)?(\d+(?:[.,]\d+)?)\s*(m3|m2|㎥|㎡|m|개소|개|대|ton|톤)(?![a-z])", re.I)
UNIT_ALIAS = {"㎥": "m3", "㎡": "m2", "톤": "ton", "ea": "개"}
STANDARD_CATALOGS = {
    "rail": {
        "directories": (("pumsem", "rail"), ("synthetic", "pumsem")),
        "label": "철도·궤도",
        "synthetic": False,
    },
    "building": {
        # Building sources can be replaced with verified rates; provenance is detected from the CSV source fields.
        "directories": (("pumsem", "building"), ("synthetic", "pumsem_building")),
        "label": "건축",
        "synthetic": False,
    },
}

# 견적서 머리글 이름 → 표준 열. 엑셀마다 달라 흔한 이름을 모았다
HEAD = {
    "name": ("품명", "공종", "항목", "명칭", "내역", "공사명", "품목"),
    "spec": ("규격", "사양"),
    "unit": ("단위",),
    "qty": ("수량",),
    "price": ("단가",),
    "amount": ("금액", "합계", "견적금액", "공급가액"),
    "note": ("비고", "적요"),
}


@dataclass
class Standard:
    code: str
    name: str
    spec: str
    unit: str
    basis: str
    labor: float = 0.0  # 단위당 노무비
    material: float = 0.0
    expense: float = 0.0  # 장비 손료 + 공구손료
    detail: list[str] = field(default_factory=list)  # "궤도공 0.062인 × 262,000"
    missing: list[str] = field(default_factory=list)  # 단가표에 없는 직종·자재

    @property
    def total(self) -> float:
        return self.labor + self.material + self.expense


def _num(v) -> float | None:
    s = re.sub(r"[,\s원₩]", "", str(v or ""))
    try:
        return float(s)
    except ValueError:
        return None


def _norm(s: str) -> str:
    return re.sub(r"[\s·()\[\]\-_/,.]", "", s or "").lower()


def _unit(u: str) -> str:
    u = (u or "").strip().lower()
    return UNIT_ALIAS.get(u, u)


def _catalog_info(catalog: str) -> dict:
    if catalog not in STANDARD_CATALOGS:
        raise ValueError(f"지원하지 않는 품셈 기준입니다: {catalog}")
    return STANDARD_CATALOGS[catalog]


def _catalog_roots(root: Path, catalog: str) -> list[Path]:
    return [root.joinpath(*directory) for directory in _catalog_info(catalog)["directories"]]


def latest_year(root: Path | None = None, catalog: str = "rail") -> int | None:
    catalog_roots = _catalog_roots(root or get_settings().raw_dir, catalog)
    years = [int(m[1]) for catalog_root in catalog_roots for p in catalog_root.rglob("pumsem_*.csv")
             if (m := re.search(r"_(\d{4})$", p.stem))]
    return max(years, default=None)


def load_standards(year: int | None = None, root: Path | None = None, diesel: float | None = None,
                   catalog: str = "rail") -> tuple[dict[str, Standard], dict]:
    """품셈 × 노임 × 자재 단가 → 공종별 단위 기준 금액. 두 번째 값은 보고서에 적을 기준 정보.
    장비 행의 '연료(ℓ/hr)'에는 경유 단가(diesel, 검토 때 입력)를 곱해 경비에 더한다. 매주 바뀌는 값이라 단가표에 넣지 않는다.
    diesel이 없으면 단가표의 '경유' 행을 쓰고, 그것도 없으면 연료비를 0원으로 넣지 않고 '경유 단가'를 빠진 항목으로 남긴다."""
    root = root or get_settings().raw_dir
    catalog_info = _catalog_info(catalog)
    catalog_roots = _catalog_roots(root, catalog)
    year = year or latest_year(root, catalog)
    if year is None:
        return {}, {}
    # 같은 연도가 실자료와 가상 자료(synthetic/)에 다 있으면 실자료를 쓴다
    find = lambda name: next(iter(sorted(
        (p for catalog_root in catalog_roots for p in catalog_root.rglob(f"{name}_{year}.csv")),
        key=lambda p: ("synthetic" in p.parts, str(p)))), None)  # noqa: E731
    pumsem_path, wages_path, materials_path = (find(name) for name in ("pumsem", "wages", "materials"))
    # 단가 칸이 빈 행(양식만 채운 상태)은 0원이 아니라 '단가 없음'으로 본다
    wages = {r["직종"]: (v, r.get("출처", "")) for r in read_rows(wages_path) if (v := _num(r.get("단가"))) is not None} if wages_path else {}
    mat_rows = read_rows(materials_path) if materials_path else []
    mats = {(r["자재"], r.get("규격", "")): (v, r.get("출처", "")) for r in mat_rows
            if (v := _num(r.get("단가"))) is not None and r.get("구분") != "연료"}
    fuel = {(r["자재"], r.get("규격", "")): v for r in mat_rows if (v := _num(r.get("연료(ℓ/hr)")))}
    if diesel is None:
        diesel = next((v for r in mat_rows if r["자재"] == "경유" and (v := _num(r.get("단가")))), None)
        diesel_src = "단가표 기본값" if diesel else ""
    else:
        diesel_src = "검토 시 입력"
    stds: dict[str, Standard] = {}
    for r in read_rows(pumsem_path) if pumsem_path else []:
        s = stds.setdefault(r["코드"], Standard(r["코드"], r["공종"], r.get("규격", ""), _unit(r["단위"]), r.get("근거", "")))
        q = _num(r["수량"]) or 0
        item, spec = r["항목"], r.get("항목규격", "")
        if r["구분"] == "노무":
            price = wages.get(item, (None, ""))[0]
            if price is None:
                s.missing.append(item)
                continue
            s.labor += q * price
            s.expense += q * price * (_num(r.get("공구손료율")) or TOOL_RATE)  # 항목에 명시된 율(예: 인력품의 2%)이 있으면 그것
            s.detail.append(f"{item} {q:g}인 × {price:,.0f}원")
        else:
            price = mats.get((item, spec), mats.get((item, ""), (None, "")))[0]
            if price is None:
                s.missing.append(f"{item} {spec}".strip())
                continue
            if r["구분"] == "재료":
                s.material += q * price
            else:
                s.expense += q * price
            s.detail.append(f"{item} {spec} {q:g} × {price:,.0f}원".replace("  ", " "))
            if lph := fuel.get((item, spec)) or fuel.get((item, "")):
                if diesel:
                    s.expense += q * lph * diesel
                    s.detail.append(f"└ 경유 {q:g}hr × {lph:g}ℓ × {diesel:,.0f}원")
                elif "경유 단가" not in s.missing:
                    s.missing.append("경유 단가")
    selected_files = [p for p in (pumsem_path, wages_path, materials_path) if p]
    wage_source = next(iter({src for _, src in wages.values()}), "")
    material_source = ", ".join(sorted({src for _, src in mats.values()}))
    sources = [wage_source, material_source, *(s.basis for s in stds.values())]
    info = {
        "year": year,
        "catalog": catalog,
        "catalog_label": catalog_info["label"],
        "synthetic": catalog_info["synthetic"] or any("synthetic" in p.parts for p in selected_files)
        or any("가상" in source for source in sources),
        "wage_source": wage_source,
        "material_source": material_source,
        "tool_rate": TOOL_RATE,
        "diesel": diesel, "diesel_source": diesel_src,
    }
    return stds, info


def _rows_matrix(path: Path) -> list[list[str]]:
    if path.suffix.lower() == ".xlsx":
        import openpyxl

        ws = openpyxl.load_workbook(io.BytesIO(path.read_bytes()), read_only=True, data_only=True).active
        return [["" if v is None else str(v).strip() for v in r] for r in ws.iter_rows(values_only=True)]
    import csv

    with path.open(encoding="utf-8-sig", newline="") as f:
        return [[c.strip() for c in r] for r in csv.reader(f)]


def read_quote(path: Path) -> list[dict]:
    """견적서 표 → [{name, spec, unit, qty, price, amount, note}]. 머리글 행은 '품명'류와 '금액'류가 함께 있는 첫 행.
    머리글 위의 제목·업체명 줄과 아래의 소계·합계 줄은 건너뛴다."""
    rows = _rows_matrix(path)
    for hi, row in enumerate(rows):
        cols = {}
        for key, names in HEAD.items():
            idx = next((i for i, c in enumerate(row) if c.replace(" ", "") in names), None)
            if idx is not None:
                cols[key] = idx
        if "name" in cols and ("amount" in cols or "price" in cols):
            break
    else:
        raise ValueError("견적서에서 '품명'과 '금액(또는 단가)' 머리글을 찾지 못했습니다.")
    items = []
    get = lambda r, k: r[cols[k]] if k in cols and cols[k] < len(r) else ""  # noqa: E731
    for r in rows[hi + 1:]:
        name = get(r, "name")
        if not name or re.search(r"(소\s*계|합\s*계|총\s*계|부가세|VAT)", name, re.I):
            continue
        qty, price, amount = _num(get(r, "qty")), _num(get(r, "price")), _num(get(r, "amount"))
        if amount is None and qty is not None and price is not None:
            amount = qty * price
        if amount is None:
            continue
        items.append({"name": name, "spec": get(r, "spec"), "unit": get(r, "unit"), "qty": qty, "price": price,
                      "amount": amount, "note": get(r, "note")})
    return items


def _bigrams(s: str) -> set[str]:
    s = _norm(s)
    return {s[i:i + 2] for i in range(len(s) - 1)} or {s}


def candidates(item: dict, stds: dict[str, Standard], k: int = 5) -> list[tuple[float, Standard]]:
    """이름은 항목명↔공종명 글자 2-gram Jaccard(0.7), 규격은 견적 규격이 공종 규격에 얼마나 들어 있는지(0.3), 단위가 같으면 +0.1.
    실제 품셈은 규격이 길어서("50kg 교량구간 3시간 차단 시공구간 30m 이하") 이름과 합쳐 Jaccard를 내면 이름이 묻힌다."""
    qn = _bigrams(item["name"])
    qs = _bigrams(item.get("spec") or "") if item.get("spec") else set()
    unit = _unit(item.get("unit", ""))
    scored = []
    for s in stds.values():
        sn = _bigrams(s.name)
        name = len(qn & sn) / len(qn | sn)
        spec = len(qs & _bigrams(s.spec)) / len(qs) if qs and s.spec else 0.0
        score = 0.7 * name + 0.3 * spec + (0.1 if unit and unit == s.unit else 0)
        scored.append((score, s))
    return sorted(scored, key=lambda x: -x[0])[:k]


MATCH_SCHEMA = {"type": "object", "properties": {"code": {"type": "string"}}, "required": ["code"]}


def match(item: dict, stds: dict[str, Standard], llm=None, memory: dict | None = None) -> tuple[Standard | None, str]:
    """→ (공종, 방법). 방법: 과거 검토 | 자동 | LLM | 유사도 | 실패."""
    if memory and (code := memory.get(_norm(item["name"] + item.get("spec", "")))) in stds:
        return stds[code], "과거 검토"
    cands = candidates(item, stds)
    if not cands:
        return None, "실패"
    top, top_s = cands[0]
    second = cands[1][0] if len(cands) > 1 else 0
    if top >= 0.6 and top - second >= 0.15:
        return top_s, "자동"
    if llm is not None:
        listing = "\n".join(f"{s.code}: {s.name} ({s.spec}, {s.unit})" for _, s in cands)
        prompt = (f"견적 항목: {item['name']} / 규격 {item.get('spec') or '-'} / 단위 {item.get('unit') or '-'}\n"
                  f"아래 품셈 공종 중 같은 작업이면 그 코드를, 없으면 빈 문자열을 code로 답하세요.\n{listing}")
        try:
            code = json.loads(llm.chat([{"role": "user", "content": prompt}], format=MATCH_SCHEMA)).get("code", "")
        except Exception:  # noqa: BLE001 — LLM이 없거나 형식이 깨지면 유사도로 대신한다
            code = None
        if code in stds:
            return stds[code], "LLM"
        if code == "":
            return None, "실패"
    return (top_s, "유사도") if top >= 0.35 else (None, "실패")


def lump_qty(item: dict, unit: str) -> float | None:
    """'1식' 항목의 실제 물량을 항목명·규격·비고에서 찾는다(예: '레일 교환 1식 (L=20m)'). 단위가 공종 단위와 같아야 한다."""
    for m in QTY_RE.finditer(" ".join(str(item.get(k) or "") for k in ("name", "spec", "note"))):
        if _unit(m[2]) == unit:
            return float(m[1].replace(",", ""))
    return None


def judge(pct: float, tol: float) -> str:
    return "과다" if pct > tol else "과소" if pct < -tol else "적정"


def review_items(items: list[dict], stds: dict[str, Standard], tol: float = 0.10, llm=None, memory: dict | None = None) -> list[dict]:
    out = []
    for it in items:
        std, how = match(it, stds, llm, memory)
        r = {**it, "code": std.code if std else None, "std_name": f"{std.name} ({std.spec})" if std else None,
             "match": how, "basis": std.basis if std else None, "lump": False}
        if std is None:
            r["verdict"] = "매칭 실패"
            out.append(r)
            continue
        lump = _unit(it.get("unit", "")) in LUMP_UNITS or it.get("qty") is None
        qty = lump_qty(it, std.unit) if lump else it["qty"]
        if lump:
            r["lump"] = True
            # 1식 금액을 품셈의 재료·노무·경비 비율로 나눈다
            r["split"] = {k: round(it["amount"] * getattr(std, k) / std.total) for k in ("material", "labor", "expense")} if std.total else None
        r["unit_std"] = round(std.total)
        r["std_unit"] = std.unit
        r["detail"] = std.detail
        if std.missing:
            r["missing"] = std.missing
        if qty:
            r["qty_used"] = qty
            r["std_amount"] = round(std.total * qty)
            r["std_split"] = {k: round(getattr(std, k) * qty) for k in ("material", "labor", "expense")}
            r["diff"] = round(it["amount"] - r["std_amount"])
            r["pct"] = round((it["amount"] / r["std_amount"] - 1) * 100, 1) if r["std_amount"] else None
            r["verdict"] = judge((r["pct"] or 0) / 100, tol)
        else:
            # 물량을 모르는 1식: 업체 금액이 품셈 단가로 몇 단위 분량인지만 알려 준다
            r["implied_qty"] = round(it["amount"] / std.total, 1) if std.total else None
            r["verdict"] = "물량 확인 필요"
        out.append(r)
    return out


def estimates_dir() -> Path:
    return get_settings().using_dir / "estimates"


def _history() -> list[dict]:
    p = estimates_dir() / "history.jsonl"
    if not p.exists():
        return []
    return [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]


def memory(catalog: str = "rail") -> dict:
    """항목명(+규격) → 공종 코드. 과거 검토에서 쓴 매칭을 다시 쓴다 (나중 기록이 우선)."""
    return {h["key"]: h["code"] for h in _history()
            if h.get("code") and h.get("catalog", "rail") == catalog}


def trends(vendor: str | None = None, exclude: str | None = None, catalog: str = "rail") -> list[dict]:
    """공종별(업체 지정 시 그 업체만) 업체/기준 비율 평균. 과거 견적 경향. exclude: 뺄 검토 id(방금 한 검토 자신)."""
    acc: dict[tuple, list[float]] = {}
    for h in _history():
        if (h.get("ratio") is None or h.get("catalog", "rail") != catalog
                or (vendor and h["vendor"] != vendor) or (exclude and h.get("review") == exclude)):
            continue
        acc.setdefault((h["vendor"], h["code"], h["std_name"]), []).append(h["ratio"])
    return [{"vendor": v, "code": c, "std_name": n, "count": len(rs), "avg_pct": round((sum(rs) / len(rs) - 1) * 100, 1)}
            for (v, c, n), rs in sorted(acc.items())]


def review(path: Path, vendor: str, tol: float = 0.10, llm=None, year: int | None = None, title: str | None = None,
           diesel: float | None = None, catalog: str = "rail") -> dict:
    stds, info = load_standards(year, diesel=diesel, catalog=catalog)
    if not stds:
        directory = _catalog_info(catalog)["directories"][0]
        expected = "Data/raw/" + "/".join((*directory, "pumsem_<연도>.csv"))
        raise ValueError(f"{expected} 품셈 기준 자료가 없습니다. 품셈·노임·자재 단가표를 확인해 주세요.")
    items = review_items(read_quote(path), stds, tol, llm, memory(catalog))
    if not items:
        raise ValueError("견적서에서 금액이 있는 항목을 찾지 못했습니다.")
    past = {(t["code"]): t for t in trends(vendor, catalog=catalog)}
    for r in items:
        if r.get("code") in past:
            r["vendor_trend"] = past[r["code"]]
    compared = [r for r in items if r.get("std_amount")]
    total, std_total = sum(r["amount"] for r in items), sum(r["std_amount"] for r in compared)
    res = {
        "id": uuid.uuid4().hex, "date": date.today().isoformat(), "vendor": vendor, "title": title or path.stem,
        "catalog": catalog, "tolerance": tol, "standard": info, "items": items,
        "summary": {
            "count": len(items), "amount": round(total), "compared_amount": round(sum(r["amount"] for r in compared)),
            "std_amount": round(std_total),
            "pct": round((sum(r["amount"] for r in compared) / std_total - 1) * 100, 1) if std_total else None,
            "verdicts": {v: sum(r["verdict"] == v for r in items) for v in ("적정", "과다", "과소", "물량 확인 필요", "매칭 실패")},
        },
    }
    save_review(res)
    with (estimates_dir() / "history.jsonl").open("a", encoding="utf-8") as f:
        for r in items:
            f.write(json.dumps({
                "date": res["date"], "vendor": vendor, "review": res["id"], "catalog": catalog,
                "key": _norm(r["name"] + (r.get("spec") or "")),
                "code": r.get("code"), "std_name": r.get("std_name"),
                "ratio": round(r["amount"] / r["std_amount"], 4) if r.get("std_amount") else None,
            }, ensure_ascii=False) + "\n")
    return res


def save_review(res: dict) -> None:
    d = estimates_dir()
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / f"{res['id']}.tmp"
    tmp.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(d / f"{res['id']}.json")


def load_review(rid: str) -> dict | None:
    if not ID_RE.fullmatch(rid):
        return None
    p = estimates_dir() / f"{rid}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def won(v) -> str:
    return "-" if v is None else f"{v:,.0f}"


def report_markdown(res: dict) -> str:
    """실정보고서 본문. 표·수치는 검토 결과 그대로 옮긴다(LLM을 거치지 않음)."""
    s, std, tol = res["summary"], res["standard"], res["tolerance"]
    catalog_note = " (가상 기준 자료)" if std.get("synthetic") else ""
    over = [r for r in res["items"] if r["verdict"] == "과다"]
    under = [r for r in res["items"] if r["verdict"] == "과소"]
    check = [r for r in res["items"] if r["verdict"] in ("물량 확인 필요", "매칭 실패")]
    lines = [
        f"# {res['vendor']} 견적 단가 적정성 검토 ({res['title']})",
        "## 1. 검토 개요",
        f"- 업체: {res['vendor']}",
        f"- 견적 금액: {won(s['amount'])}원 ({s['count']}개 항목)",
        f"- 검토 기준: {std.get('catalog_label', '표준품셈')} {std['year']}년 표준품셈{catalog_note}, "
        f"노임 {std['wage_source']}, 자재 {std['material_source']}, 공구손료 노무비의 {std['tool_rate'] * 100:g}%"
        + (f", 경유 {std['diesel']:,.0f}원/ℓ({std.get('diesel_source', '')})" if std.get("diesel") else ""),
        f"- 적정 판단 범위: 품셈 기준 대비 ±{tol * 100:g}%",
        "## 2. 검토 결과",
        "| 항목 | 규격 | 수량 | 업체 금액 | 품셈 기준 | 차이 | 판정 |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in res["items"]:
        qty = r.get("qty_used") or r.get("qty")
        if r.get("lump") and not r.get("qty_used"):
            qty = f"1 {r.get('unit') or '식'}"
        else:
            qty = "-" if qty is None else f"{qty:g} {r.get('std_unit') or r.get('unit') or ''}".strip()
        pct = "-" if r.get("pct") is None else f"{r['pct']:+.1f}%"
        lines.append(f"| {r['name']} | {r.get('spec') or '-'} | {qty} | {won(r['amount'])} | {won(r.get('std_amount'))} | {pct} | {r['verdict']} |")
    lump = [r for r in res["items"] if r.get("split")]
    if lump:
        lines += ["## 3. 일괄(1식) 항목 분해 (품셈 비율 적용)", "| 항목 | 재료비 | 노무비 | 경비 | 비고 |", "|---|---|---|---|---|"]
        for r in lump:
            note = f"품셈 단가로 약 {r['implied_qty']:g}{r['std_unit']} 분량" if r.get("implied_qty") else ""
            lines.append(f"| {r['name']} | {won(r['split']['material'])} | {won(r['split']['labor'])} | {won(r['split']['expense'])} | {note} |")
    no = 4 if lump else 3
    agent = res.get("agent") or {}
    if agent.get("analysis"):
        lines += [f"## {no}. 항목별 원인 분석 (AI 보조 분석, 담당자 검토 필요)", *agent["analysis"]]
        if agent.get("questions"):
            lines += ["", "업체 확인 요청 사항", *(f"- {q}" for q in agent["questions"])]
        no += 1
    lines.append(f"## {no}. 종합 의견")
    if s["std_amount"]:
        lines.append(f"- 비교 가능한 항목 합계 {won(s['compared_amount'])}원은 품셈 기준 {won(s['std_amount'])}원 대비 {s['pct']:+.1f}%임.")
    if over:
        lines.append("- 과다 항목: " + ", ".join(f"{r['name']}({r['pct']:+.1f}%)" for r in over) + ". 산출 근거 제출 및 단가 조정 협의 필요.")
    if under:
        lines.append("- 과소 항목: " + ", ".join(f"{r['name']}({r['pct']:+.1f}%)" for r in under) + ". 누락 공정·부실 시공 여부 확인 필요.")
    if check:
        lines.append("- 확인 필요: " + ", ".join(f"{r['name']}({r['verdict']})" for r in check) + ". 물량 또는 해당 공종을 업체에 확인 필요.")
    if not (over or under or check):
        lines.append(f"- 전 항목이 품셈 기준 ±{tol * 100:g}% 이내로 적정함.")
    lines.append("- 본 검토는 표준품셈 기준 산출액과의 비교이며, 현장 여건(야간·차단 작업 할증 등)은 별도 검토 필요.")
    return "\n".join(lines)

