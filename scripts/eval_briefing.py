"""안전교육 브리핑 성능 평가: 작업계획서 OCR(비전 모델) 정확도·속도, 검토 LLM 속도·출력.

정답은 코레일 실자료에서 사람이 옮긴 것이라 git 미추적 폴더에 둔다: Data/코레일 자료/briefing_gold.json
  python scripts/eval_briefing.py --ocr --vlm qwen3.5:9b gemma4:12b
  python scripts/eval_briefing.py --review --llm qwen2.5:14b qwen2.5:7b
결과: eval/results/briefing_<시각>.json
"""

import argparse
import json
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ollama import Client  # noqa: E402

from app.briefing import plan_reader  # noqa: E402
from app.briefing.review import build_briefing  # noqa: E402
from app.briefing.risk_table import parse_codes, risk_table  # noqa: E402
from app.config import ROOT, get_settings  # noqa: E402
from app.generation.llm import LLM  # noqa: E402
from app.schemas import WorkPlan  # noqa: E402


def _files(gold: dict):
    return [(f, g) for f, g in gold.items() if not f.startswith("_")]


def eval_ocr(model: str, gold: dict, client: Client) -> dict:
    s = get_settings()
    rows, page_times = [], []
    files = _files(gold)
    # 첫 호출은 모델 적재 시간이 섞여 따로 뺀다
    plan_reader._vlm_page(client, plan_reader.pdf_pages((s.korail_dir / files[0][0]).read_bytes())[0], model)
    for fname, golds in files:
        parts = []
        for i, png in enumerate(plan_reader.pdf_pages((s.korail_dir / fname).read_bytes()), 1):
            t0 = time.perf_counter()
            try:
                data = plan_reader._vlm_page(client, png, model)
                parts.append((i, plan_reader.page_to_partial(data), plan_reader.is_header(data)))
            except Exception as e:  # noqa: BLE001
                print(f"  {fname} {i}쪽 실패: {e}")
            page_times.append(time.perf_counter() - t0)
        plans = plan_reader.merge_pages(parts)
        for k, g in enumerate(golds):
            p = plans[k] if k < len(plans) else None
            want, got = parse_codes(g["risk"]), (p.risk_codes if p else [])
            rows.append({
                "file": fname, "plan": k + 1, "gold_codes": want, "got_codes": got, "got_risk_text": p.risk_text if p else "",
                "codes_exact": want == got, "tp": len(set(want) & set(got)), "n_gold": len(want), "n_got": len(got),
                "no_gold": g["no"], "no_got": p.no if p else "",
                "no_exact": None if g["no"] is None else (p is not None and p.no.replace(" ", "") == g["no"]),
                "tasks": p.tasks if p else [], "pages": p.pages if p else [],
            })
        mine = [r for r in rows if r["file"] == fname]
        print(f"  {fname}: 계획서 {len(plans)}건(정답 {len(golds)}) | 코드 일치 {sum(r['codes_exact'] for r in mine)}/{len(golds)}"
              f" | {' / '.join(r['got_risk_text'] or '-' for r in mine)}")
    tp, ng, nr = (sum(r[k] for r in rows) for k in ("tp", "n_gold", "n_got"))
    nos = [r["no_exact"] for r in rows if r["no_exact"] is not None]
    return {
        "model": model, "plans": len(rows),
        "codes_exact_rate": round(sum(r["codes_exact"] for r in rows) / len(rows), 3),
        "code_precision": round(tp / nr, 3) if nr else 0.0, "code_recall": round(tp / ng, 3) if ng else 0.0,
        "no_exact_rate": round(sum(nos) / len(nos), 3) if nos else None,
        "sec_per_page_median": round(statistics.median(page_times), 1), "sec_per_page_max": round(max(page_times), 1),
        "pages": len(page_times), "rows": rows,
    }


def eval_review(model: str, gold: dict, client: Client) -> dict:
    """정답 코드로 계획서를 만들어(OCR 오류 배제) 검토 LLM의 속도와 출력을 본다."""
    table = risk_table()
    llm = LLM(client=client, model=model)
    llm.chat([{"role": "user", "content": "준비"}])  # 모델 적재
    out, times = [], []
    cases = [(f, k, g) for f, gs in _files(gold) for k, g in enumerate(gs) if g["risk"]]
    for fname, k, g in cases:
        codes = parse_codes(g["risk"])
        kind = "건축" if any(c.startswith("건축") for c in codes) else "설비"
        plan = WorkPlan(no=g["no"] or "", site="부산역", risk_text=g["risk"], risk_codes=codes,
                        tasks=[table[c].content for c in codes if c.startswith(kind)][:4])
        t0 = time.perf_counter()
        r = build_briefing(llm, plan, table)
        times.append(time.perf_counter() - t0)
        out.append({"file": fname, "plan": k + 1, "sec": round(times[-1], 1), "checkpoints": len(r.checkpoints),
                    "specific_first": bool(r.checkpoints) and not r.checkpoints[0].code.startswith(("공통-", "사무-")),
                    "suggested": [c.code for c in r.codes if c.suggested], "step_review": r.step_review,
                    "safety_review": r.safety_review, "titles": [f"{c.code} {c.title}" for c in r.checkpoints],
                    "script": r.script_parts})
        print(f"  {fname} #{k + 1}: {times[-1]:.1f}s, 체크포인트 {len(r.checkpoints)}, 권고 {out[-1]['suggested']}")
    return {"model": model, "cases": len(out), "sec_median": round(statistics.median(times), 1), "sec_max": round(max(times), 1),
            "specific_first_rate": round(sum(o["specific_first"] for o in out) / len(out), 3), "rows": out}


def main():
    s = get_settings()
    ap = argparse.ArgumentParser()
    ap.add_argument("--ocr", action="store_true")
    ap.add_argument("--review", action="store_true")
    ap.add_argument("--vlm", nargs="+", default=[s.briefing_vlm_model])
    ap.add_argument("--llm", nargs="+", default=[s.briefing_llm_model])
    ap.add_argument("--gold", type=Path, default=s.korail_dir.parent / "briefing_gold.json")
    a = ap.parse_args()
    gold = json.loads(a.gold.read_text(encoding="utf-8"))
    client = Client(host=s.ollama_url, timeout=900)
    result = {"time": datetime.now().isoformat(timespec="seconds"), "ocr": [], "review": []}
    for m in a.vlm if a.ocr else []:
        print(f"[OCR] {m}")
        result["ocr"].append(eval_ocr(m, gold, client))
    for m in a.llm if a.review else []:
        print(f"[검토] {m}")
        result["review"].append(eval_review(m, gold, client))
    print("\n== 요약 ==")
    for r in result["ocr"]:
        print(f"OCR {r['model']}: 코드 완전일치 {r['codes_exact_rate']}, 정밀도 {r['code_precision']}, 재현율 {r['code_recall']}, "
              f"관리번호 {r['no_exact_rate']}, 쪽당 {r['sec_per_page_median']}s(최대 {r['sec_per_page_max']}s)")
    for r in result["review"]:
        print(f"검토 {r['model']}: 중앙 {r['sec_median']}s(최대 {r['sec_max']}s), 작업 코드 우선 {r['specific_first_rate']}")
    out = ROOT / "eval" / "results" / f"briefing_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"→ {out}")


if __name__ == "__main__":
    main()
