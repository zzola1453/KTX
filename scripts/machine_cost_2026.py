"""2026 건설공사 표준품셈 [공통부문] 제8장 건설기계 → 궤도공사 장비의 시간당 기계경비 → materials_2026.csv 장비 행.

시간당 기계경비 = 손료 + 운전경비
- 손료(8-1-6 12항) = 기계가격(8-5, 천원, 부가세 제외) × 1000 × 시간당 손료계수 합계(8-3, ×10^-7), 원 미만 절사
- 운전경비(8-4) = 주연료(ℓ/hr) × 경유 단가 × (1 + 잡재료율) + 조종원(인/일) × 운전사 노임 ÷ 8
  · 경유 단가는 매주 바뀌므로 여기서 곱하지 않는다. 단가표에는 고정분(손료+운전원)을 '단가'로,
    주연료×(1+잡재료율)을 '연료(ℓ/hr)'로 적고, 견적 검토 때 입력한 경유 단가를 곱한다(estimate.load_standards).
  · 운전사 구분(8-1-6 5항): 굴착기·지게차·기중기 = 건설기계운전사, 살수차 = 화물차운전사, 양로기 등 소형 = 일반기계운전사
  · 굴착기에 부착용집게를 달면 굴착기 잡재료율을 16%로 하고 집게 손료를 더한다(8-4 [주] ⑤)
- 레일절단기·레일천공기·침목천공기·파워렌치·타이템퍼는 8-4에 운전경비가 없고 각 품(4-6-2~4-6-6)이
  "주연료와 잡재료비는 인력품의 5%"로 정한다 → 여기서는 손료만, 5%는 pumsem의 공구손료율 열(3% + 5%)로 넣는다.
- 모터카·자갈화차는 8-3·8-5에 없다 → 단가 없음으로 남긴다.

옮긴 값은 원문 PDF(2026+건설공사표준품셈원문정오표1차+반영.PDF)에서 읽었다: 8-3 손료계수는 책 229~273쪽, 8-4는 275~285쪽, 8-5는 287~305쪽.
운전사 노임은 Data/pumsem/wages_2026.csv(대한건설협회 2026 상반기)에서 읽는다.
'운전사 노임을 상시 고용 월정액으로 계상'(8-1-6 6항)과 손료 보정(8-1-7)은 반영하지 않는다(일 노임 ÷ 8).

실행: python scripts/machine_cost_2026.py
출력: Data/pumsem/machine_cost_2026.csv(계산 내역), Data/pumsem/materials_2026.csv의 장비 행 갱신(+ '경유' 행, 단가는 비워 둠)
"""

import csv
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "Data" / "pumsem"

# (자재 키 이름, 규격) → 계산 재료. price: 8-5 천원, coef: 8-3 시간당 손료계수 합계(×10^-7)
# fuel: 8-4 경유 ℓ/hr, misc: 잡재료율, op: (운전사 직종, 인/일)
MACHINES = [
    # 굴착기 단독 (도상자갈철거(기계) 2-2-12)
    dict(key=("굴착기", "0.2㎥"), parts=[("0201-0020 굴착기(무한궤도) 0.2㎥", 66538, 2085)], fuel=5.0, misc=0.21, op=("건설기계운전사", 1)),
    # 굴착기 + 부착용집게: 잡재료 16%, 집게 손료 추가
    dict(key=("굴착기+부착용집게", "0.2㎥"), parts=[("0201-0020 굴착기(무한궤도) 0.2㎥", 66538, 2085), ("7206-0020 부착용 집게 0.2㎥", 4942, 7435)],
         fuel=5.0, misc=0.16, op=("건설기계운전사", 1)),
    dict(key=("굴착기+부착용집게", "0.6㎥"), parts=[("0201-0060 굴착기(무한궤도) 0.6㎥", 112342, 2085), ("7206-0070 부착용 집게 0.6~0.8㎥", 7783, 7435)],
         fuel=10.2, misc=0.16, op=("건설기계운전사", 1)),
    dict(key=("지게차", "5ton"), parts=[("2502-0050 지게차 5.0ton", 47714, 1500)], fuel=5.7, misc=0.37, op=("건설기계운전사", 1)),
    # 품에는 '크레인'만 적혀 있어 철도 현장에서 흔한 타이어식(2104)으로 본다. 무한궤도식(2101)이면 계수·가격이 다르다
    dict(key=("크레인", "20ton"), parts=[("2104-0020 크레인(타이어) 20ton", 233376, 2298)], fuel=5.4, misc=0.39, op=("건설기계운전사", 1)),
    dict(key=("크레인", "50ton"), parts=[("2104-0050 크레인(타이어) 50ton", 520694, 1737)], fuel=10.0, misc=0.57, op=("건설기계운전사", 1)),
    dict(key=("살수차", "16,000L"), parts=[("7204-0160 물탱크(살수차) 16,000ℓ", 90649, 2113)], fuel=12.9, misc=0.30, op=("화물차운전사", 1)),
    dict(key=("양로기", "11.19㎾"), parts=[("7954-1119 양로기 11.19㎾", 33032, 2799)], fuel=1.6, misc=0.16, op=("일반기계운전사", 1)),
    # 손료만 (연료·잡재료는 품의 '인력품 5%')
    dict(key=("레일절단기", "40.64㎝"), parts=[("7620-0003 절단기 40.64㎝", 2010, 6132)]),
    dict(key=("레일천공기", "1.49㎾"), parts=[("7950-0149 레일천공기 1.49㎾", 3128, 3220)]),
    dict(key=("침목천공기", "2.46㎾"), parts=[("7952-0246 침목천공기 2.46㎾", 997, 3220)]),
    dict(key=("파워렌치", "6.6㎾"), parts=[("7951-0066 파워렌치 6.6㎾", 7507, 2799)]),
    dict(key=("타이템퍼", "3400회/min"), parts=[("7953-3400 타이템퍼 3400회/min", 18768, 4935)]),
]
SRC = "2026 표준품셈 8-3·8-4·8-5"


def wages() -> dict[str, float]:
    with (ROOT / "wages_2026.csv").open(encoding="utf-8-sig") as f:
        return {r["직종"]: float(r["단가"]) for r in csv.DictReader(f) if r.get("단가")}


def compute(w: dict[str, float]) -> list[dict]:
    """장비별 고정분(손료+운전원, 원/hr)과 연료 소모량(ℓ/hr, 잡재료 포함). 경유 단가는 곱하지 않는다."""
    out = []
    for m in MACHINES:
        loss = sum(math.floor(price * 1000 * coef * 1e-7) for _, price, coef in m["parts"])
        lph = round(m.get("fuel", 0) * (1 + m.get("misc", 0)), 3)
        op_name, op_n = m.get("op", (None, 0))
        op = op_n * w[op_name] / 8 if op_name else 0
        out.append({
            "자재": m["key"][0], "규격": m["key"][1], "손료": loss, "운전원": round(op), "고정분": round(loss + op),
            "연료(ℓ/hr)": lph,
            "근거": "; ".join(f"{n} 가격 {p:,}천원×계수 {c:,}" for n, p, c in m["parts"])
                    + (f"; 경유 {m['fuel']}ℓ/hr×(1+잡재료 {m['misc']:.0%})" if m.get("fuel") else "; 연료·잡재료는 품의 인력품 5%")
                    + (f"; {op_name} {op_n}인×{w[op_name]:,.0f}원÷8" if op_name else ""),
        })
    return out


def main() -> None:
    rows = compute(wages())
    with (ROOT / "machine_cost_2026.csv").open("w", encoding="utf-8-sig", newline="") as f:
        wr = csv.DictWriter(f, list(rows[0]))
        wr.writeheader()
        wr.writerows(rows)
    # materials_2026.csv: 장비 행만 계산값으로 바꾸고 나머지(자재) 행은 그대로 둔다
    mpath = ROOT / "materials_2026.csv"
    src = mpath if mpath.exists() else ROOT / "materials_2026_양식.csv"
    with src.open(encoding="utf-8-sig") as f:
        mats = list(csv.DictReader(f))
    calc = {(r["자재"], r["규격"]): r for r in rows}
    for r in mats:
        r.setdefault("연료(ℓ/hr)", "")
        if (k := (r["자재"], r["규격"])) in calc:
            c = calc[k]
            r["단가"], r["단위"], r["출처"] = c["고정분"], "hr", f"{SRC} 계산(손료+운전원, 연료 별도)"
            r["연료(ℓ/hr)"] = c["연료(ℓ/hr)"] or ""
    if not any(r["자재"] == "경유" for r in mats):
        mats.append({"자재": "경유", "규격": "", "단위": "ℓ", "단가": "", "구분": "연료",
                     "출처": "매주 바뀜: 견적 검토 화면에서 입력(여기 적으면 입력이 없을 때 기본값)", "연료(ℓ/hr)": ""})
    with mpath.open("w", encoding="utf-8-sig", newline="") as f:
        wr = csv.DictWriter(f, ["자재", "규격", "단위", "단가", "구분", "출처", "연료(ℓ/hr)"])
        wr.writeheader()
        wr.writerows(mats)
    if src != mpath:
        src.unlink()
    for r in rows:
        fuel = f" + 경유 {r['연료(ℓ/hr)']:g}ℓ/hr" if r["연료(ℓ/hr)"] else ""
        print(f"{r['자재']} {r['규격']}: 손료 {r['손료']:,} + 운전원 {r['운전원']:,} = {r['고정분']:,}원/hr{fuel}")
    left = [f"{r['자재']} {r['규격']}".strip() for r in mats if not r["단가"]]
    print(f"\n단가 없는 항목 {len(left)}개: " + ", ".join(left))


if __name__ == "__main__":
    main()
