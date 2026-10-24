from app.ingest.chunker import chunk_markdown
from app.ingest.error_codes import load_error_code_table, load_failure_history, load_glossary
from app.ingest.pipeline import build_chunks, mark_updated
from app.retrieval.bm25 import BM25Index, tokenize
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.router import Route
from app.schemas import Chunk

MD = """# M09 시험 매뉴얼

> ※ 본 문서는 임의 생성(가상) 자료임.

| 판 | 개정일 |
|---|---|
| 제1판 | 2024-03-15 |

# 1 총칙

## 1.1 목적

목적 본문이다

# 2 전차선

## 2.1 전차선 단선

![그림 M09-01 가선](../images/M09-01_가선.png)

[그림 M09-01] 가선
- ① 전차선
조치 절차는 다음과 같다
1) 관제에 보고한다.

### 2.1.1 세부

세부 본문.

## 2.2 처짐

### 2.2.1 현상

처짐 본문.
"""


def test_markdown_sections_and_figures(tmp_path):
    p = tmp_path / "M09_시험.md"
    p.write_text(MD, encoding="utf-8")
    cs = chunk_markdown(p, "M09_시험", "synthetic/manuals/M09_시험.md")
    assert [c.chunk_id for c in cs] == ["M09_시험:front:0", "M09_시험:1.1:0", "M09_시험:2.1:0", "M09_시험:2.2:0"]
    assert "제1판 | 2024-03-15" in cs[0].text and "---" not in cs[0].text
    c = cs[2]
    assert c.section_path == "2장 전차선 > 2.1 전차선 단선" and c.page_start == 2
    assert c.figure_refs == ["synthetic/images/M09-01_가선.png"]
    assert "![" not in c.text and "[그림 M09-01] 가선" in c.text
    # Markdown 줄은 앞 줄에 이어 붙이지 않는다
    assert "- ① 전차선\n조치 절차는 다음과 같다\n1) 관제에 보고한다." in c.text


def test_csv_loaders(tmp_path):
    ec = tmp_path / "error_codes.csv"
    ec.write_text(
        "﻿equipment,maker,code,symptom,cause,action,severity,manual_ref\n"
        "판토그래프,한빛중공업,pt101,상승 불능,공기압 저하,MR압력 확인,중,M01 2.1\n",
        encoding="utf-8",
    )
    [c] = load_error_code_table(ec, "error_codes", "synthetic/tables/error_codes.csv")
    assert c.doc_type == "error_code" and c.error_code == "PT101" and c.chunk_id == "error_codes:row1"
    assert c.meta == {"severity": "중", "manual_ref": "M01 2.1", "maker": "한빛중공업", "row": 1}
    assert "증상: 상승 불능" in c.text

    fh = tmp_path / "failure_history.csv"
    fh.write_text(
        "id,date,location,equipment,error_code,symptom,cause,action,result,downtime_min,manual_ref,team\n"
        "H001,2025-01-02,대전역,판토그래프,PT101,상승 불능,호스 파손,호스 교체,복구,35,M01 2.1,대전차량사업소\n",
        encoding="utf-8",
    )
    [h] = load_failure_history(fh, "failure_history", "synthetic/tables/failure_history.csv")
    assert h.doc_type == "repair_report" and h.meta["downtime_min"] == 35 and h.meta["row"] == 1 and h.meta["id"] == "H001"

    gl = tmp_path / "glossary.csv"
    gl.write_text("term,abbr,definition,manual_ref\n주차단기,VCB,주회로를 끊는 차단기,M01 2.3\n", encoding="utf-8")
    [g] = load_glossary(gl, "glossary", "synthetic/tables/glossary.csv")
    assert g.doc_type == "glossary" and g.meta["term"] == "주차단기" and g.meta["abbr"] == "VCB"


def test_build_chunks_discovery_skips_forms(tmp_path):
    raw = tmp_path / "raw"
    (raw / "synthetic" / "manuals").mkdir(parents=True)
    (raw / "synthetic" / "forms").mkdir()
    (raw / "synthetic" / "manuals" / "M09_시험.md").write_text(MD, encoding="utf-8")
    (raw / "synthetic" / "forms" / "F01.md").write_text("## 1.1 양식\n본문", encoding="utf-8")
    (raw / "synthetic" / "README.md").write_text("## 1.1 안내\n본문", encoding="utf-8")
    rep = tmp_path / "reports" / "abc"
    rep.mkdir(parents=True)
    (rep / "보고.md").write_text(
        "# 사고 보고\n\n| 보고일시 | 2026 |\n|---|---|\n\n## 1. 발생 개요\n- 내용: 단선\n\n## 참고 근거\n\n"
        "[1] 2.1.3 조치 절차 — synthetic/manuals/M09_시험.md p.2\n\n[2] 전차선 CT-21 — synthetic/tables/error_codes.csv p.0\n",
        encoding="utf-8",
    )
    (tmp_path / "reports" / "hnd").mkdir()
    (tmp_path / "reports" / "hnd" / "인계.md").write_text(
        "# 교대 인수인계서\n\n[1] 2.1 단선 — synthetic/manuals/M09_시험.md p.2\n", encoding="utf-8"
    )
    chunks, _ = build_chunks(raw, None, tmp_path / "reports")
    assert {c.source_file for c in chunks} == {"synthetic/manuals/M09_시험.md", "reports/abc/보고.md", "reports/hnd/인계.md"}
    r, h = chunks[-2:]
    assert r.doc_type == "repair_report" and r.section_title == "사고 보고" and "보고일시 | 2026" in r.text
    # 참고 근거에서 유사 사례 연결용 manual_ref(## 단위)·고장코드를 뽑는다. 인수인계서는 사례로 잇지 않는다
    assert r.meta["manual_ref"] == "M09 2.1" and r.error_code == "CT-21"
    assert h.meta["manual_ref"] is None and h.error_code is None


def _c(cid, sec, text, doc="d", updated=None):
    return Chunk(chunk_id=cid, doc_id=doc, source_file="d.md", page_start=1, page_end=1, section_no=sec, text=text, updated=updated)


def test_change_tracking():
    new = [_c("d:1.1:0", "1.1", "같음"), _c("d:1.2:0", "1.2", "바뀜")]
    assert mark_updated(new, None) == [] and new[0].updated is None  # 처음 색인

    prev = [_c("d:1.1:0", "1.1", "같음", updated="2025-01-01"), _c("d:1.2:0", "1.2", "원래"), _c("d:1.3:0", "1.3", "삭제")]
    new += [_c("d:1.4:0", "1.4", "신설"), _c("e:1.1:0", "1.1", "새 문서", doc="e")]
    ch = mark_updated(new, prev, today="2026-10-25")
    assert [c.updated for c in new] == ["2025-01-01", "2026-10-25", "2026-10-25", None]
    assert {(x["section_no"], x["change"]) for x in ch} == {("1.2", "changed"), ("1.4", "added"), ("1.3", "removed")}


def test_change_tracking_table_row_insert():
    """표 중간에 행을 넣어도 뒤 행(행 번호가 밀린 행)은 개정으로 보지 않는다 (코드·id 기준 비교)"""
    def row(i, code, text):
        return Chunk(chunk_id=f"ec:row{i}", doc_id="ec", source_file="t.csv", doc_type="error_code",
                     page_start=0, page_end=0, text=text, error_code=code)
    prev = [row(1, "PT101", "a"), row(2, "PT102", "b")]
    new = [row(1, "PT101", "a"), row(2, "PT100", "신규"), row(3, "PT102", "b")]
    ch = mark_updated(new, prev, today="2026-10-25")
    assert [c.updated for c in new] == [None, "2026-10-25", None] and len(ch) == 1


class FakeEmbedder:
    def embed_one(self, q):
        return [0.0]


class FakeStore:
    def __init__(self):
        self.conds = []

    def search(self, vector, limit, conditions=None):
        self.conds.append(conditions)
        return []


def _table_chunk(cid, doc_type, text, **kw):
    return Chunk(chunk_id=cid, doc_id=cid.split(":")[0], source_file="t.csv", doc_type=doc_type, page_start=0, page_end=0, text=text, **kw)


def test_retrieval_excludes_cases_and_finds_codes():
    chunks = [
        _table_chunk("m:1.1:0", "manual", "판토그래프 상승 불능 조치"),
        _table_chunk("ec:row1", "error_code", "판토그래프 에러코드 EL-12 상승 불능", error_code="EL-12"),
        _table_chunk("fh:row1", "repair_report", "판토그래프 상승 불능 이력"),
        _table_chunk("gl:row1", "glossary", "판토그래프", meta={"term": "판토그래프", "abbr": "PT", "definition": "집전장치"}),
    ]
    store = FakeStore()
    r = HybridRetriever(FakeEmbedder(), store, BM25Index(chunks))
    hits = r.retrieve("판토그래프 상승 불능", Route(kind="manual"))
    assert {h[0].doc_type for h in hits} <= {"manual", "error_code"} and len(hits) == 2
    assert store.conds[-1] == {"doc_type": ["manual", "error_code"]}
    assert [h[0].chunk_id for h in r.retrieve("판토그래프", Route(kind="error_code", conditions={"doc_type": "error_code"}))] == ["ec:row1"]
    assert [h[0].chunk_id for h in r.search_cases("판토그래프 상승 불능")] == ["fh:row1"]

    assert r.has_error_codes and r.find_error_code("el12").chunk_id == "ec:row1" and r.find_error_code("EL-13") is None
    assert r.glossary() == [{"term": "판토그래프", "abbr": "PT", "definition": "집전장치", "manual_ref": None}]
    assert "el12" in tokenize("EL-12 발생") and "el-12" in tokenize("EL-12 발생")
