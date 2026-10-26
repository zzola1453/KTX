"""자료실: Data/raw 원본 목록, 원문 링크, 사람이 한 검수 결과(Data/review/review.json)."""

import json
import os
import threading
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from app.config import get_settings
from app.schemas import LibraryItem

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}
KIND_BY_DIR = {"manuals": "manual", "tables": "table", "forms": "form", "images": "image", "training": "scenario",
               "pumsem": "table", "quotes": "quote"}
_lock = threading.Lock()


def raw_root() -> Path:
    return get_settings().raw_dir.resolve()


def safe_path(rel: str) -> Path:
    """Data/raw 기준 상대경로를 실제 파일로. 밖으로 나가거나(../, 절대경로) 없는 파일이면 ValueError."""
    root = raw_root()
    p = (root / rel).resolve()
    if not p.is_relative_to(root) or not p.is_file():
        raise ValueError(rel)
    return p


def canon(rel: str) -> str:
    """검수 키로 쓸 정규 경로. 'synthetic/./a.md', 역슬래시, 절대경로가 같은 파일을 서로 다른 키로 남기지 않게."""
    return safe_path(rel).relative_to(raw_root()).as_posix()


def kind_of(rel: str) -> str:
    parts = rel.split("/")
    if rel.lower().endswith(".pdf"):
        return "pdf"
    if parts[-1].lower() == "readme.md":
        return "readme"
    if parts[0] == "uploads":
        return "upload"
    if len(parts) > 2 and parts[0] == "synthetic":
        return KIND_BY_DIR.get(parts[1], "other")
    return "other"


def tree() -> list[LibraryItem]:
    root = raw_root()
    files = sorted(root.glob("*.pdf")) + sorted((root / "synthetic").rglob("*")) + sorted((root / "uploads").rglob("*"))
    reviews = load_reviews()
    out = []
    for p in files:
        if not p.is_file() or p.name.startswith("."):
            continue
        rel = p.relative_to(root).as_posix()
        out.append(LibraryItem(path=rel, name=p.name, kind=kind_of(rel), review=reviews.get(rel, {}).get("")))
    return out


def load_reviews() -> dict:
    path = get_settings().review_path
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_review(rel: str, section: str | None, status: str, note: str | None, user: str | None) -> dict:
    """{path: {section: {...}}}로 덮어쓴다. section ""는 파일 전체."""
    rel = canon(rel)
    entry = {"status": status, "note": note or "", "user": user or "", "updated": datetime.now().isoformat(timespec="seconds")}
    path = get_settings().review_path
    with _lock:
        data = load_reviews()
        data.setdefault(rel, {})[section or ""] = entry
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
        os.replace(tmp, path)  # 쓰다 끊겨도 기존 파일이 깨지지 않게
    return entry


def file_url(rel: str) -> str:
    return "/files/" + quote(rel)


def library_url(rel: str, anchor: str = "") -> str:
    return f"/library?f={quote(rel)}" + (f"#{anchor}" if anchor else "")


def manual_url(manual_ref: str | None) -> str:
    """'M01 2.1' → 자료실 해당 섹션 링크. 매뉴얼 파일이 없으면 ""."""
    doc, _, sec = (manual_ref or "").strip().partition(" ")
    if not doc:
        return ""
    hit = next(iter(sorted((raw_root() / "synthetic" / "manuals").glob(f"{doc}_*.md"))), None)
    return library_url(hit.relative_to(raw_root()).as_posix(), f"s-{sec.strip()}" if sec.strip() else "") if hit else ""


def source_url(c) -> str:
    """출처 카드의 '원문 보기' 링크 (Chunk → URL). 규약: Context/feature_contract.md 'Source.url'."""
    sf = c.source_file
    if sf.startswith("reports/"):  # 작성된 보고서 (B2): reports/<id>/<name>.md
        return f"/reports/{sf.split('/')[1]}/md"
    ext = Path(sf).suffix.lower()
    if ext == ".pdf":
        return f"{file_url(sf)}#page={c.page_start}"
    if ext == ".csv":
        row = (getattr(c, "meta", None) or {}).get("row")
        return library_url(sf, f"r-{row}" if row is not None else "")
    return library_url(sf, f"s-{c.section_no}" if c.section_no else "")


def figure_urls(c) -> list[str]:
    return [file_url(f) for f in getattr(c, "figure_refs", None) or [] if Path(f).suffix.lower() in IMAGE_EXT]
