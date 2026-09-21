"""CLI 질의. 사용법:
  python scripts/ask.py "운행 중 열차 화재 시 기관사 조치는?"          # 검색 + 답변 생성
  python scripts/ask.py --retrieve-only --mode dense "질문"             # 검색 결과만
"""

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")

from app.deps import build_retriever, get_service  # noqa: E402
from app.retrieval.router import route  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("question")
    ap.add_argument("--retrieve-only", action="store_true")
    ap.add_argument("--mode", default="hybrid", choices=["hybrid", "dense", "bm25"])
    ap.add_argument("--top-k", type=int, default=5)
    ap.add_argument("--rerank", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING)

    if args.retrieve_only:
        rt = route(args.question)
        hits = build_retriever(rerank=args.rerank).retrieve(args.question, rt, args.top_k, mode=args.mode)
        print(f"route={rt.kind} codes={rt.error_codes}")
        for i, (c, s) in enumerate(hits, 1):
            print(f"[{i}] {s:.4f} {c.section_path} (p.{c.page_label}, {c.org})\n    {c.text[:120]!r}")
        return

    svc = get_service()
    sid, rt, hits, answer = svc.answer(args.question, top_k=args.top_k)
    print(answer)
    print("\n--- 출처 ---")
    for i, (c, s) in enumerate(hits, 1):
        print(f"[{i}] {c.section_path} (p.{c.page_label}, {c.org}) score={s:.4f}")


if __name__ == "__main__":
    main()
