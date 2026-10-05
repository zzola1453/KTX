"""구어체·후속 질문 평가. 질의 재작성을 켠 것과 끈 것을 비교한다.

  python scripts/eval_colloquial.py --no-rewrite --label base     # 기준선 (정규식 후속 질문 판정)
  python scripts/eval_colloquial.py --label rewrite               # 질의 재작성 (섹션 제목 목록 포함)
  python scripts/eval_colloquial.py --no-vocab --label novocab    # 섹션 제목 목록 없이
  python scripts/eval_colloquial.py --generate --label rewrite    # + 답변 생성 (앞 대화도 실제로 답하게 함)
  python scripts/eval_colloquial.py --data eval/qa_golden.jsonl   # 정돈된 질문이 나빠지지 않는지 (type=clean)

데이터 (eval/qa_colloquial.jsonl): {id, split: dev|holdout, type, history: [앞 질문...], question, gold}
  type: colloquial(구어체) | followup(앞 대화를 이어받아야 함) | switch(주제 전환, 앞 대화를 붙이면 틀림) | oos(문서 밖)
검색 평가는 앞 대화의 답변을 생략하고 질문만 이력에 넣는다. 재작성 프롬프트는 dev만 보고 고칠 것.
"""

import argparse
import json
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

from app.deps import build_service  # noqa: E402
from app.generation.chat import cite_numbers, cited_hits, is_found  # noqa: E402
from app.retrieval.router import route  # noqa: E402


def load(path: Path) -> list[dict]:
    items = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    for it in items:
        it.setdefault("history", [])
        it.setdefault("split", "-")
        it.setdefault("type", "clean" if it["gold"] else "oos")
    return items


def history_msgs(questions: list[str]) -> list[dict]:
    return [m for q in questions for m in ({"role": "user", "content": q}, {"role": "assistant", "content": "(답변 생략)"})]


def eval_retrieval(items: list[dict], svc, k: int = 5) -> list[dict]:
    rows = []
    for it in items:
        if not it["gold"]:
            continue
        rt = route(it["question"])
        t0 = time.perf_counter()
        sq, queries = svc.search_queries(it["question"], history_msgs(it["history"]))
        dt = time.perf_counter() - t0
        if rt.kind in ("meta", "clarify"):
            hits = []
        elif len(queries) == 1:
            hits = svc.retriever.retrieve(queries[0], rt, k)
        else:
            hits = svc.retriever.retrieve_many(queries, rt, k, svc.query_weights(queries))
        secs = [c.section_no for c, _ in hits]
        rank = next((i for i, s in enumerate(secs, 1) if s in it["gold"]), None)
        rows.append({"id": it["id"], "split": it["split"], "type": it["type"], "route": rt.kind, "rank": rank,
                     "queries": queries, "got": secs, "rewrite_s": round(dt, 2)})
        print(f"  {it['id']:4s} rank={rank or '-'}  {' | '.join(queries)[:90]}")
    return rows


def summarize_retrieval(rows: list[dict]) -> dict:
    groups = {"all": rows}
    for key in ("type", "split"):
        for v in sorted({r[key] for r in rows}):
            groups[f"{key}={v}"] = [r for r in rows if r[key] == v]
    out = {}
    for name, sub in groups.items():
        n = len(sub)
        out[name] = {
            "n": n,
            "hit@1": round(sum(r["rank"] == 1 for r in sub) / n, 3),
            "hit@3": round(sum(bool(r["rank"]) and r["rank"] <= 3 for r in sub) / n, 3),
            "hit@5": round(sum(bool(r["rank"]) for r in sub) / n, 3),
            "mrr": round(sum(1 / r["rank"] for r in sub if r["rank"]) / n, 3),
        }
    return out


def eval_generation(items: list[dict], svc) -> list[dict]:
    rows = []
    for it in items:
        sid = None
        for h in it["history"]:  # 앞 대화를 실제로 주고받아 세션 이력을 만든다
            sid, *_ = svc.answer(h, sid)
        t0 = time.perf_counter()
        _, _, hits, answer = svc.answer(it["question"], sid)
        dt = time.perf_counter() - t0
        found = is_found(answer)
        cited = [c.section_no for c, _ in cited_hits(answer, hits)]
        ok = bool(it["gold"])
        rows.append({
            "id": it["id"], "split": it["split"], "type": it["type"], "found": found,
            "found_correct": found == ok,
            "cite_correct": any(s in it["gold"] for s in cited) if ok and found else None,
            "cite_precise": all(s in it["gold"] for s in cited) if ok and found else None,
            "no_cite_marks": (not cite_numbers(answer)) if found else None,
            # 통과: 답할 질문은 답하고 출처가 전부 정답, 문서 밖 질문은 거절
            "pass": (found and bool(cited) and all(s in it["gold"] for s in cited)) if ok else not found,
            "latency_s": round(dt, 2), "cited": cited, "answer": answer,
        })
        print(f"  {it['id']:4s} pass={rows[-1]['pass']!s:5s} found={found} cited={cited[:3]} {dt:.1f}s")
    return rows


def summarize_generation(rows: list[dict]) -> dict:
    def mean(key, sub):
        vals = [r[key] for r in sub if r[key] is not None]
        return round(sum(vals) / len(vals), 3) if vals else None

    groups = {"all": rows}
    for key in ("type", "split"):
        for v in sorted({r[key] for r in rows}):
            groups[f"{key}={v}"] = [r for r in rows if r[key] == v]
    out = {name: {"n": len(sub), "pass_rate": mean("pass", sub), "found_correct": mean("found_correct", sub),
                  "citation_acc": mean("cite_correct", sub), "citation_precise": mean("cite_precise", sub)}
           for name, sub in groups.items()}
    out["no_cite_marks_rate"] = mean("no_cite_marks", rows)
    out["latency_median_s"] = round(statistics.median(r["latency_s"] for r in rows), 2)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "eval" / "qa_colloquial.jsonl"))
    ap.add_argument("--no-rewrite", action="store_true", help="질의 재작성 끄기 (기준선)")
    ap.add_argument("--no-vocab", action="store_true", help="재작성 프롬프트에서 섹션 제목 목록 빼기")
    ap.add_argument("--generate", action="store_true")
    ap.add_argument("--model", default=None)
    ap.add_argument("--label", default="run")
    args = ap.parse_args()

    items = load(Path(args.data))
    svc = build_service(model=args.model, rewrite=not args.no_rewrite, vocab=not args.no_vocab)
    report: dict = {"date": datetime.now().isoformat(timespec="seconds"), "label": args.label, "data": args.data,
                    "model": svc.llm.model, "rewrite": svc.rewriter is not None, "vocab": not args.no_vocab}

    rows = eval_retrieval(items, svc)
    report["retrieval"] = summarize_retrieval(rows)
    report["retrieval_rows"] = rows
    if svc.rewriter is not None:
        report["rewrite_stats"] = dict(svc.rewriter.stats)
        report["rewrite_median_s"] = round(statistics.median(r["rewrite_s"] for r in rows), 2)
    print(json.dumps(report["retrieval"], ensure_ascii=False))

    if args.generate:
        grows = eval_generation(items, svc)
        report["generation"] = summarize_generation(grows)
        report["generation_rows"] = grows
        if svc.selector is not None:
            report["select_stats"] = dict(svc.selector.stats)
        print(json.dumps(report["generation"], ensure_ascii=False, indent=1))

    out = ROOT / "eval" / "results"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"colloquial_{args.label}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"saved -> {path}")


if __name__ == "__main__":
    main()
