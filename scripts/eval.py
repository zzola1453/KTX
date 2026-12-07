"""평가. 사용법:
  python scripts/eval.py                   # 검색만: dense / bm25 / hybrid 비교 (Hit@1, Hit@5, MRR)
  python scripts/eval.py --rerank          # + hybrid+rerank (sentence-transformers 필요)
  python scripts/eval.py --set synthetic   # 임의 생성 매뉴얼(M01~M07) 평가셋. gold가 "M01 2.1"(문서+섹션) 형식
  python scripts/eval.py --generate        # + 답변 생성 평가 (답변 여부 정확도, 인용 정확도, 키워드 재현율, 지연시간)
결과는 eval/results/ 에 JSON·Markdown으로 저장한다.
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

from app.deps import build_retriever, build_service  # noqa: E402
from app.generation.chat import cite_numbers, cited_hits, is_found  # noqa: E402
from app.retrieval.router import fix_terms, route  # noqa: E402


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def gold_hit(c, gold: list[str]) -> bool:
    """gold 형식: PDF 평가셋은 섹션번호("2.3.4.3") 그대로 비교.
    문서 접두("M01 2.1")가 있으면 그 매뉴얼의 해당 섹션·하위 섹션(2.1.3 등) 또는 manual_ref가 같은 고장코드 행이면 정답."""
    no = c.section_no or ""
    for g in gold:
        doc, _, sec = g.partition(" ")
        if not sec:
            if no == g:
                return True
        elif (getattr(c, "meta", None) or {}).get("manual_ref") == g or (
            c.doc_id.startswith(doc) and (no == sec or no.startswith(sec + "."))
        ):
            return True
    return False


def label(c) -> str:
    return f"{c.doc_id[:3]} {c.section_no}" if c.doc_id[:1] == "M" else str(c.section_no)


def rank_of(hits, gold: list[str]) -> int | None:
    for i, (c, _) in enumerate(hits, 1):
        if gold_hit(c, gold):
            return i
    return None


def eval_retrieval(items: list[dict], retriever, mode: str, k: int = 5) -> dict:
    ranks = []
    misses = []
    for it in items:
        q = fix_terms(it["question"])  # 서비스와 같이 오타·용어 교정을 거친다 (스크린도어 → 승강장 안전문)
        hits = retriever.retrieve(q, route(q), top_k=k, mode=mode)
        r = rank_of(hits, it["gold"])
        ranks.append(r)
        if r is None:
            misses.append({"id": it["id"], "question": it["question"], "gold": it["gold"],
                           "got": [label(c) for c, _ in hits[:3]]})
    n = len(ranks)
    return {
        "hit@1": sum(1 for r in ranks if r == 1) / n,
        "hit@3": sum(1 for r in ranks if r and r <= 3) / n,
        "hit@5": sum(1 for r in ranks if r and r <= 5) / n,
        "mrr": sum(1 / r for r in ranks if r) / n,
        "misses": misses,
    }


def eval_generation(items: list[dict], svc) -> dict:
    rows = []
    for it in items:
        t0 = time.perf_counter()
        _, _, hits, answer = svc.answer(it["question"])  # 질문마다 새 세션
        dt = time.perf_counter() - t0
        answerable = bool(it["gold"])
        found = is_found(answer)
        cited_chunks = [c for c, _ in cited_hits(answer, hits)]
        cited = [label(c) for c in cited_chunks]
        kw = it.get("keywords") or []
        rows.append({
            "id": it["id"], "question": it["question"], "answerable": answerable, "found": found,
            "found_correct": found == answerable,
            "cite_correct": (any(gold_hit(c, it["gold"]) for c in cited_chunks) if answerable and found else None),
            # 화면에 뜨는 출처가 전부 맞아야 통과 (하나라도 엉뚱한 섹션이면 실패)
            "cite_precise": (all(gold_hit(c, it["gold"]) for c in cited_chunks) if answerable and found else None),
            # [n] 표기를 빠뜨리면 cited_hits가 검색 결과 전체를 출처로 내보낸다
            "no_cite_marks": (not cite_numbers(answer) if found else None),
            "keyword_recall": (sum(1 for w in kw if w in answer) / len(kw) if kw and found else None),
            "latency_s": round(dt, 2), "cited": cited, "answer": answer,
        })
        print(f"  {it['id']} found={found} cited={cited[:3]} {dt:.1f}s")

    def mean(key, subset):
        vals = [r[key] for r in subset if r[key] is not None]
        return round(sum(vals) / len(vals), 3) if vals else None

    ans = [r for r in rows if r["answerable"]]
    neg = [r for r in rows if not r["answerable"]]
    return {
        "answered_rate(answerable)": round(sum(r["found"] for r in ans) / len(ans), 3) if ans else None,
        "refusal_rate(out_of_scope)": round(sum(not r["found"] for r in neg) / len(neg), 3) if neg else None,
        "citation_acc": mean("cite_correct", ans),
        "citation_precise": mean("cite_precise", ans),
        "no_cite_marks_rate": mean("no_cite_marks", rows),
        "keyword_recall": mean("keyword_recall", ans),
        "latency_median_s": round(statistics.median(r["latency_s"] for r in rows), 2),
        "rows": rows,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "eval" / "qa_golden.jsonl"))
    ap.add_argument("--set", choices=["golden", "synthetic"], help="평가셋 이름 (eval/qa_<이름>.jsonl). --data보다 우선")
    ap.add_argument("--rerank", action="store_true")
    ap.add_argument("--generate", action="store_true")
    ap.add_argument("--model", default=None, help="생성 평가 모델 (기본: .env LLM_MODEL). gemini:<모델>·openai:<모델>은 외부 API — 공개·가상 자료만")
    ap.add_argument("--no-select", action="store_true", help="근거 선택 단계 끄기")
    args = ap.parse_args()

    items = load(ROOT / "eval" / f"qa_{args.set}.jsonl" if args.set else Path(args.data))
    answerable = [it for it in items if it["gold"]]
    report: dict = {"date": datetime.now().isoformat(timespec="seconds"), "n_answerable": len(answerable),
                    "n_out_of_scope": len(items) - len(answerable), "retrieval": {}}

    retriever = build_retriever(rerank=False)
    modes = [("dense", retriever, "dense"), ("bm25", retriever, "bm25"), ("hybrid", retriever, "hybrid")]
    if args.rerank:
        modes.append(("hybrid+rerank", build_retriever(rerank=True), "hybrid"))
    for name, r, mode in modes:
        res = eval_retrieval(answerable, r, mode)
        report["retrieval"][name] = res
        print(f"{name:14s} hit@1={res['hit@1']:.3f} hit@3={res['hit@3']:.3f} hit@5={res['hit@5']:.3f} mrr={res['mrr']:.3f}")

    if args.generate:
        svc = build_service(model=args.model, select=not args.no_select)
        if args.rerank:
            svc.retriever = build_retriever(rerank=True)
        report["generation"] = eval_generation(items, svc)
        report["generation"]["model"] = svc.llm.model
        report["generation"]["select"] = svc.selector is not None
        if svc.selector is not None:
            report["generation"]["select_stats"] = dict(svc.selector.stats)
        if hasattr(svc.llm, "usage"):
            report["generation"]["usage"] = svc.llm.usage
        g = report["generation"]
        print({k: v for k, v in g.items() if k != "rows"})

    out = ROOT / "eval" / "results"
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    (out / f"eval_{stamp}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    lines = [f"# 평가 결과 {report['date']}", "", "| 검색 방식 | Hit@1 | Hit@3 | Hit@5 | MRR |", "|---|---|---|---|---|"]
    for name, res in report["retrieval"].items():
        lines.append(f"| {name} | {res['hit@1']:.3f} | {res['hit@3']:.3f} | {res['hit@5']:.3f} | {res['mrr']:.3f} |")
    if "generation" in report:
        g = report["generation"]
        lines += ["", f"## 생성 ({g['model']})", ""] + [f"- {k}: {v}" for k, v in g.items() if k not in ("rows", "model")]
    (out / f"eval_{stamp}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"saved -> {out / f'eval_{stamp}.md'}")


if __name__ == "__main__":
    main()
