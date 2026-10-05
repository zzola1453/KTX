"""섹션 혼동 평가. 비슷한 상황·기관·주체의 섹션을 섞어 답하는지 본다.

  python scripts/eval_confusion.py [--repeat 2] [--label baseline]

통과 조건 (모두 만족):
  found        : "찾을 수 없음"이 아님
  must         : 정답 섹션의 핵심 표현이 답변에 있음 ("바깥|밖"처럼 |로 같은 뜻의 표현을 허용)
  forbid       : 혼동 섹션에만 있는 표현이 답변에 없음
  cite_precise : 답변이 인용한 섹션이 모두 gold 안에 있음
dev = 튜닝에 쓴 알려진 오답, holdout = 튜닝에 쓰지 않은 문항
"""

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

from app.deps import build_service  # noqa: E402
from app.generation.chat import cited_hits, is_found  # noqa: E402


def judge(it: dict, answer: str, hits) -> dict:
    cited = [c.section_no for c, _ in cited_hits(answer, hits)]
    r = {
        "found": is_found(answer),
        "must": all(any(alt in answer for alt in w.split("|")) for w in it["must"]),
        "forbid": not any(w in answer for w in it["forbid"]),
        "cite_precise": bool(cited) and all(s in it["gold"] for s in cited),
        "cited": cited,
    }
    r["pass"] = r["found"] and r["must"] and r["forbid"] and r["cite_precise"]
    return r


def run_confusion(items: list[dict], svc, repeat: int = 1) -> tuple[list[dict], dict]:
    """문항마다 repeat회 답변을 받아 채점한다. (rows, split별 요약) 반환"""
    rows = []
    for it in items:
        for k in range(repeat):
            t0 = time.perf_counter()
            _, _, hits, answer = svc.answer(it["question"])
            dt = time.perf_counter() - t0
            j = judge(it, answer, hits)
            rows.append({"id": it["id"], "split": it["split"], "try": k, "latency_s": round(dt, 2), **j, "answer": answer})
            flags = "".join(f" !{n}" for n in ("found", "must", "forbid", "cite_precise") if not j[n])
            print(f"{it['id']}#{k} {'PASS' if j['pass'] else 'FAIL'}{flags} cited={j['cited']} {dt:.1f}s")

    summary = {}
    for split in ("dev", "holdout", "all"):
        sub = [r for r in rows if split == "all" or r["split"] == split]
        summary[split] = {
            "pass_rate": round(sum(r["pass"] for r in sub) / len(sub), 3),
            **{n: round(sum(r[n] for r in sub) / len(sub), 3) for n in ("must", "forbid", "cite_precise")},
            "n": len(sub),
        }
    lat = sorted(r["latency_s"] for r in rows)
    summary["latency_median_s"] = lat[len(lat) // 2]
    return rows, summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "eval" / "qa_confusion.jsonl"))
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--label", default="run")
    ap.add_argument("--model", default=None)
    ap.add_argument("--no-select", action="store_true", help="근거 선택 단계 끄기 (기준선 비교용)")
    ap.add_argument("--graph", action="store_true", help="그래프 확장 켜기 (무관한 근거를 덧붙여 혼동이 늘지 않는지 확인용)")
    args = ap.parse_args()

    items = [json.loads(line) for line in Path(args.data).read_text(encoding="utf-8").splitlines() if line.strip()]
    svc = build_service(model=args.model, select=not args.no_select, graph=args.graph)
    if args.graph and svc.expander is None:
        sys.exit("graph.json 이 없습니다. scripts/build_graph.py 를 먼저 실행하세요.")
    rows, summary = run_confusion(items, svc, args.repeat)
    if svc.selector is not None:
        summary["select_stats"] = dict(svc.selector.stats)
    if svc.expander is not None:
        summary["graph_stats"] = dict(svc.expander.stats)
    print(json.dumps(summary, ensure_ascii=False, indent=1))

    out = ROOT / "eval" / "results"
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    (out / f"confusion_{args.label}_{stamp}.json").write_text(
        json.dumps({"label": args.label, "model": svc.llm.model, "summary": summary, "rows": rows}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
