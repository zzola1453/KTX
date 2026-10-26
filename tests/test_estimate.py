import json

from app.ingest.error_codes import load_any_table
from app.ingest.loader import load_docx
from app.services import estimate as e


def write(p, text):
    p.write_text(text, encoding="utf-8-sig")
    return p


def standards(tmp_path):
    write(tmp_path / "wages_2026.csv", "직종,단가,출처\n궤도공,200000,노임\n보통인부,100000,노임\n")
    write(tmp_path / "materials_2026.csv", "자재,규격,단위,단가,출처\n레일,50kgN,m,100000,자재\n굴삭기,0.7m3,hr,50000,장비\n")
    write(tmp_path / "pumsem_2026.csv", "코드,공종,규격,단위,구분,항목,항목규격,수량,근거\n"
          "T-1,레일 교환,50kgN,m,노무,궤도공,,0.1,제1절\nT-1,레일 교환,50kgN,m,노무,보통인부,,0.1,제1절\n"
          "T-1,레일 교환,50kgN,m,재료,레일,50kgN,1,제1절\nC-1,터파기,굴삭기,m3,경비,굴삭기,0.7m3,0.1,제2절\n")
    write(tmp_path / "pumsem_2025.csv", "코드,공종,규격,단위,구분,항목,항목규격,수량,근거\n")  # 최신 연도(2026)를 써야 한다
    return e.load_standards(root=tmp_path)


def test_standard_unit_price_is_labor_material_expense_plus_tool_rate(tmp_path):
    stds, info = standards(tmp_path)
    t = stds["T-1"]
    assert info["year"] == 2026
    assert (t.labor, t.material) == (30000, 100000)
    assert t.expense == 30000 * e.TOOL_RATE  # 공구손료
    assert stds["C-1"].expense == 5000


def test_review_compares_flags_and_splits_lump_items(tmp_path):
    stds, _ = standards(tmp_path)
    q = write(tmp_path / "q.csv", "견적서\n업체: 가나\nNo,품명,규격,단위,수량,단가,금액\n"
              "1,레일 교환,50kg,m,10,150000,\"1,500,000\"\n"
              "2,레일 교환 공사,50kgN,식,1,,2600000\n"   # 비고 없이 이름에 물량 없음 → 물량 확인
              "3,레일 교환 공사 (L=20m),50kgN,식,1,,2600000\n"
              "4,현장 정리,,식,1,,500000\n,소계,,,,,7200000\n,부가세,,,,,720000\n")
    items = e.read_quote(q)
    assert [i["name"] for i in items] == ["레일 교환", "레일 교환 공사", "레일 교환 공사 (L=20m)", "현장 정리"]
    r = e.review_items(items, stds, tol=0.10)
    assert r[0]["std_amount"] == 1309000 and r[0]["verdict"] == "과다"  # 130,900원/m × 10m
    assert r[1]["verdict"] == "물량 확인 필요" and r[1]["implied_qty"] == round(2600000 / 130900, 1)
    assert sum(r[1]["split"].values()) == 2600000
    assert r[2]["qty_used"] == 20 and r[2]["verdict"] == "적정"  # 2,618,000 기준 대비 -0.7%
    assert r[3]["verdict"] == "매칭 실패"


def test_llm_decides_ambiguous_match_and_memory_wins(tmp_path):
    stds, _ = standards(tmp_path)

    class LLM:
        def chat(self, messages, format=None):
            return json.dumps({"code": "C-1"})

    item = {"name": "토공", "spec": "", "unit": "m3"}
    assert e.match(item, stds, LLM()) == (stds["C-1"], "LLM")
    assert e.match(item, stds, None, {"토공": "T-1"})[1] == "과거 검토"


def test_report_markdown_has_table_and_opinion(tmp_path):
    stds, info = standards(tmp_path)
    items = e.review_items([{"name": "레일 교환", "spec": "50kgN", "unit": "m", "qty": 10, "price": None, "amount": 2000000}], stds)
    res = {"vendor": "가나", "title": "t", "tolerance": 0.1, "standard": info, "items": items,
           "summary": {"count": 1, "amount": 2000000, "compared_amount": 2000000, "std_amount": 1309000, "pct": 52.8}}
    md = e.report_markdown(res)
    assert "| 레일 교환 | 50kgN | 10 m | 2,000,000 | 1,309,000 | +52.8% | 과다 |" in md
    assert "과다 항목: 레일 교환(+52.8%)" in md


def test_any_table_groups_rows_by_first_column(tmp_path):
    p = write(tmp_path / "x.csv", "코드,항목\nA,1\nA,2\nB,3\n")
    chunks = load_any_table(p, "x", "x.csv")
    assert len(chunks) == 2 and "항목: 2" in chunks[0].text


def test_docx_loader_reads_paragraphs_and_tables(tmp_path):
    from docx import Document

    d = Document()
    d.add_paragraph("계약 개요")
    t = d.add_table(rows=1, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "금액", "500만원"
    d.save(tmp_path / "a.docx")
    texts = [b.text for b in load_docx(tmp_path / "a.docx")[0].blocks]
    assert texts == ["계약 개요", "금액 | 500만원"]
