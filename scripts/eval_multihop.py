"""여러 섹션을 이어야 하는 질문 평가. 그래프 확장을 켠 것과 끈 것을 비교한다.

  python scripts/eval_multihop.py --label base             # 기준선 (그래프 끔)
  python scripts/eval_multihop.py --graph --label graph    # scripts/build_graph.py 를 먼저 실행

통과 조건 (모두 만족):
  found        : "찾을 수 없음"이 아님
  must         : 각 섹션의 핵심 표현이 답변에 있음 ("초과|미달"처럼 |로 같은 뜻 허용)
  forbid       : 혼동 섹션에만 있는 표현이 답변에 없음
  hops_cited   : hops의 섹션 묶음마다 하나 이상을 답변이 인용함 (한쪽 섹션만으로 답하면 실패)
  cite_precise : 인용한 섹션이 모두 hops 또는 ok 안에 있음
hops_in_evidence 는 통과 조건이 아니라 진단용이다 (답변 단계에 넘어간 근거에 모든 묶음이 들어 있었는지).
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

CHECKS = ("found", "must", "forbid", "hops_cited", "cite_precise")


def covers(hops: list[list[str]], sections: list[str]) -> bool:
    return all(any(s in sections for s in group) for group in hops)


def judge(it: dict, answer: str, hits) -> dict:
    cited = [c.section_no for c, _ in cited_hits(answer, hits)]
    allowed = {s for group in it["hops"] for s in group} | set(it.get("ok", []))
    r = {
        "found": is_found(answer),
        "must": all(any(alt in answer for alt in w.split("|")) for w in it["must"]),
        "forbid": not any(w in answer for w in it["forbid"]),
        "hops_cited": covers(it["hops"], cited),
        "cite_precise": bool(cited) and all(s in allowed for s in cited),
        "hops_in_evidence": covers(it["hops"], [c.section_no for c, _ in hits]),
        "cited": cited,
    }
    r["pass"] = all(r[n] for n in CHECKS)
    return r


def summarize(rows: list[dict]) -> dict:
    def rate(sub, key):
        return round(sum(r[key] for r in sub) / len(sub), 3) if sub else None

    out = {}
    groups = {"all": rows}
    for key in ("split", "type"):
        for v in sorted({r[key] for r in rows}):
            groups[f"{key}={v}"] = [r for r in rows if r[key] == v]
    for name, sub in groups.items():
        out[name] = {"n": len(sub), "pass_rate": rate(sub, "pass"), "hops_in_evidence": rate(sub, "hops_in_evidence"),
                     **{n: rate(sub, n) for n in CHECKS[1:]}}
    lat = sorted(r["latency_s"] for r in rows)
    out["latency_median_s"] = lat[len(lat) // 2]
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "eval" / "qa_multihop.jsonl"))
    ap.add_argument("--graph", action="store_true", help="그래프 확장 켜기")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--label", default="run")
    ap.add_argument("--model", default=None)
    args = ap.parse_args()

    items = [json.loads(line) for line in Path(args.data).read_text(encoding="utf-8").splitlines() if line.strip()]
    svc = build_service(model=args.model, graph=args.graph)
    if args.graph and svc.expander is None:
        sys.exit("graph.json 이 없습니다. scripts/build_graph.py 를 먼저 실행하세요.")

    rows = []
    for it in items:
        for k in range(args.repeat):
            t0 = time.perf_counter()
            _, _, hits, answer = svc.answer(it["question"])
            dt = time.perf_counter() - t0
            j = judge(it, answer, hits)
            path = list(svc.expander.last) if svc.expander else []
            rows.append({"id": it["id"], "split": it["split"], "type": it["type"], "try": k, "latency_s": round(dt, 2),
                         **j, "evidence": [c.section_no for c, _ in hits], "graph_path": path, "answer": answer})
            flags = "".join(f" !{n}" for n in CHECKS if not j[n])
            hop = " ".join(f"{p['from']}→'{p['concept']}'→{p['to']}" for p in path)
            print(f"{it['id']}#{k} {'PASS' if j['pass'] else 'FAIL'}{flags} cited={j['cited']} {dt:.1f}s {hop}")

    summary = summarize(rows)
    if svc.selector is not None:
        summary["select_stats"] = dict(svc.selector.stats)
    if svc.expander is not None:
        summary["graph_stats"] = dict(svc.expander.stats)
    print(json.dumps(summary, ensure_ascii=False, indent=1))

    out = ROOT / "eval" / "results"
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    (out / f"multihop_{args.label}_{stamp}.json").write_text(
        json.dumps({"label": args.label, "model": svc.llm.model, "graph": svc.expander is not None,
                    "summary": summary, "rows": rows}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
