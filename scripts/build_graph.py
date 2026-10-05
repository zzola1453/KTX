"""개념 그래프 만들기. 사용법: python scripts/build_graph.py [--model qwen2.5:14b] [--fresh]

Data/using/chunks.jsonl(먼저 scripts/ingest.py 실행)을 읽어 청크마다 LLM으로 개념을 뽑고
Data/using/graph.json 을 쓴다. 추출 결과는 graph_extract.jsonl 에 쌓아 두므로 중간에 멈춰도 이어서 돈다.
--fresh: 쌓아 둔 추출 결과를 버리고 처음부터 (프롬프트를 고쳤을 때).
엣지 규칙(store.py)만 고쳤다면 --fresh 없이 다시 돌리면 LLM 호출 없이 graph.json만 새로 쓴다.
"""

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")

from app.config import get_settings  # noqa: E402
from app.generation.llm import LLM  # noqa: E402
from app.graph.extract import extract_concepts  # noqa: E402
from app.graph.store import ConceptGraph, build_links  # noqa: E402
from app.ingest.pipeline import read_jsonl  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=None)
    ap.add_argument("--fresh", action="store_true")
    args = ap.parse_args()

    s = get_settings()
    chunks = read_jsonl(s.chunks_path)
    cache = s.using_dir / "graph_extract.jsonl"
    if args.fresh and cache.exists():
        cache.unlink()
    extracted = {}
    if cache.exists():
        for line in cache.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            extracted[row["chunk_id"]] = row["concepts"]

    llm = LLM(model=args.model)
    llm.options = {**llm.options, "num_predict": 400}  # 목록이 끝나지 않는 폭주 생성 방지 (정상 출력은 100토큰 안팎)
    t0 = time.perf_counter()
    with cache.open("a", encoding="utf-8") as f:
        for i, c in enumerate(chunks, 1):
            if c.chunk_id in extracted:
                continue
            concepts = extract_concepts(llm, c)
            if concepts is None:
                continue
            extracted[c.chunk_id] = concepts
            f.write(json.dumps({"chunk_id": c.chunk_id, "concepts": concepts}, ensure_ascii=False) + "\n")
            f.flush()
            print(f"[{i}/{len(chunks)}] {c.section_no} {concepts['defines']}")

    links, defines = build_links(chunks, extracted)
    ConceptGraph(links, defines).save(s.graph_path)
    print(f"chunks={len(chunks)} 설명 청크={len(defines)} links={len(links)} "
          f"({time.perf_counter() - t0:.0f}s, {llm.model}) -> {s.graph_path}")


if __name__ == "__main__":
    main()
