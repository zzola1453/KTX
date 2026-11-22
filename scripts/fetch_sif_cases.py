"""산업안전보건공단 '사망사고 고위험요인(SIF) 아카이브'를 한 번에 받아 파일로 저장한다.

    python scripts/fetch_sif_cases.py          # → Data/public/sif_cases.jsonl

브리핑의 '비슷한 작업 사고사례' 근거 자료. 사내망 서버는 인터넷이 안 될 수 있어 실행 중에 API를 부르지 않고,
인터넷 되는 PC에서 이 스크립트로 받아 둔 파일만 쓴다. 공공데이터(이용허락 제한 없음)라 git에 넣는다.

- 인증키: `.env`의 DATA_GO_KR_KEY (공공데이터포털 활용신청, 개발계정 하루 1,000회).
- 호출 주소는 명세서(hwp)의 `/B552468/sifArchive`가 아니라 `/B552468/sifArchive/view` (뒤를 빼면 오류 12).
- cateSeCd: 0 = 건설업(공종 분류·재해형태 있음), 1 = 전업종(업종 분류·고위험작업 상황). 검색어(disasterOverview)는
  필수라 '%'로 전부 받는다(공백은 0건).
"""

import json
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "Data" / "public" / "sif_cases.jsonl"
URL = "https://apis.data.go.kr/B552468/sifArchive/view"
CATEGORIES = {"0": "건설업", "1": "전업종"}
ROWS = 1000


def service_key() -> str:
    key = os.environ.get("DATA_GO_KR_KEY", "")
    env = ROOT / ".env"
    if not key and env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("DATA_GO_KR_KEY="):
                key = line.split("=", 1)[1].strip()
    if not key:
        raise SystemExit(".env에 DATA_GO_KR_KEY가 없습니다 (공공데이터포털 인증키)")
    return key


def fetch_page(key: str, cate: str, page: int) -> tuple[list[dict], int]:
    q = urllib.parse.urlencode({"serviceKey": key, "callApiId": "1170", "cateSeCd": cate, "disasterOverview": "%",
                                "pageNo": page, "numOfRows": ROWS})
    with urllib.request.urlopen(f"{URL}?{q}", timeout=120) as r:
        d = json.loads(r.read().decode("utf-8"))
    if d.get("header", {}).get("resultCode") != "00":
        raise SystemExit(f"API 오류: {d.get('header')}")
    body = d.get("body", {})
    items = (body.get("items") or {}).get("item") or []
    return (items if isinstance(items, list) else [items]), int(body.get("totalCount") or 0)


def main() -> None:
    key = service_key()
    rows, seen = [], set()
    for cate, label in CATEGORIES.items():
        page, total = 1, None
        while True:
            items, total = fetch_page(key, cate, page)
            for it in items:
                sig = (it.get("cateSeNm"), it.get("disasterOverview"))
                if sig in seen:
                    continue
                seen.add(sig)
                rows.append({k: (v.strip() if isinstance(v, str) else v) for k, v in it.items()})
            if not items or page * ROWS >= total:
                break
            page += 1
            time.sleep(0.3)
        print(f"{label}: {total}건")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8") as f:
        for i, r in enumerate(rows, 1):
            f.write(json.dumps({"id": f"SIF-{i:05d}", **r}, ensure_ascii=False) + "\n")
    print(f"저장 {len(rows)}건 → {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
