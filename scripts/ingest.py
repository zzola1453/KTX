"""사용법: python scripts/ingest.py [--no-figures] [--dry-run]

--dry-run: 청킹만 하고 Data/using/chunks.jsonl 을 쓴다 (Ollama·Qdrant 불필요, 청크 검수용).
"""

import argparse
import logging
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import get_settings  # noqa: E402
from app.ingest import pipeline  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-figures", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    if args.dry_run:
        s = get_settings()
        chunks, n_fig = pipeline.build_chunks(s.raw_dir, None if args.no_figures else s.figures_dir, s.using_dir / "reports")
        changes = pipeline.track_changes(chunks, s.chunks_path, s.using_dir / "changes.json")
        pipeline.write_jsonl(chunks, s.chunks_path)
        by_type = Counter(c.doc_type for c in chunks)
        print(f"chunks={len(chunks)} {dict(by_type)} changed_sections={len(changes)} figures={n_fig} -> {s.chunks_path}")
        return

    res = pipeline.run(extract_figs=not args.no_figures)
    print(res.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
