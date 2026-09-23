"""CLI 질의. 사용법:
  python scripts/ask.py                                                # 대화 모드 (이전 대화를 이어감, 빈 줄/exit로 종료)
  python scripts/ask.py "운행 중 열차 화재 시 기관사 조치는?"          # 한 번만 질문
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
    ap.add_argument("question", nargs="?", help="생략하면 대화 모드")
    ap.add_argument("--retrieve-only", action="store_true")
    ap.add_argument("--mode", default="hybrid", choices=["hybrid", "dense", "bm25"])
    ap.add_argument("--top-k", type=int, default=5)
    ap.add_argument("--rerank", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING)

    if args.question is None:
        if args.retrieve_only:
            ap.error("--retrieve-only 에는 질문이 필요합니다")
        chat_loop(args.top_k)
        return

    if args.retrieve_only:
        rt = route(args.question)
        hits = build_retriever(rerank=args.rerank).retrieve(args.question, rt, args.top_k, mode=args.mode)
        print(f"route={rt.kind} codes={rt.error_codes}")
        for i, (c, s) in enumerate(hits, 1):
            print(f"[{i}] {s:.4f} {c.section_path} (p.{c.page_label}, {c.org})\n    {c.text[:120]!r}")
        return

    _, _, hits, answer = get_service().answer(args.question, top_k=args.top_k)
    print_answer(answer, hits)


def print_answer(answer: str, hits) -> None:
    print(answer)
    if not hits:  # 메타 질문·거절 응답은 출처가 없다
        return
    print("\n--- 출처 ---")
    for i, (c, s) in enumerate(hits, 1):
        print(f"[{i}] {c.section_path} (p.{c.page_label}, {c.org}) score={s:.4f}")


def chat_loop(top_k: int) -> None:
    """같은 세션으로 이어서 질문한다. 후속 질문("그럼 서울교통공사는?")도 앞 대화를 참고한다."""
    svc = get_service()
    sid = None
    print("대화 모드입니다. 빈 줄이나 exit를 입력하면 종료합니다.")
    while True:
        try:
            question = input("\n질문> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if question in ("", "exit", "quit"):
            break
        sid, _, hits, answer = svc.answer(question, session_id=sid, top_k=top_k)
        print()
        print_answer(answer, hits)


if __name__ == "__main__":
    main()
