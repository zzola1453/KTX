import json

from app.ingest.error_codes import load_any_table
from app.ingest.loader import load_docx
from app.services import estimate as e


def write(p, text):
    p.write_text(text, encoding="utf-8-sig")
    return p


def standards(tmp_path):
    rail = tmp_path / "pumsem" / "rail"
    rail.mkdir(parents=True, exist_ok=True)
    write(rail / "wages_2026.csv", "직종,단가,출처\n궤도공,200000,노임\n보통인부,100000,노임\n")
    write(rail / "materials_2026.csv", "자재,규격,단위,단가,출처\n레일,50kgN,m,100000,자재\n굴삭기,0.7m3,hr,50000,장비\n")
    write(rail / "pumsem_2026.csv", "코드,공종,규격,단위,구분,항목,항목규격,수량,근거\n"
          "T-1,레일 교환,50kgN,m,노무,궤도공,,0.1,제1절\nT-1,레일 교환,50kgN,m,노무,보통인부,,0.1,제1절\n"
          "T-1,레일 교환,50kgN,m,재료,레일,50kgN,1,제1절\nC-1,터파기,굴삭기,m3,경비,굴삭기,0.7m3,0.1,제2절\n")
    write(rail / "pumsem_2025.csv", "코드,공종,규격,단위,구분,항목,항목규격,수량,근거\n")  # 최신 연도(2026)를 써야 한다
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


def test_blank_price_is_missing_and_item_tool_rate_and_real_over_synthetic(tmp_path):
    syn = tmp_path / "synthetic"
    syn = syn / "pumsem"
    syn.mkdir(parents=True)
    write(syn / "wages_2026.csv", "직종,단가,출처\n궤도공,999999,가상\n")
    write(syn / "pumsem_2026.csv", "코드,공종,규격,단위,구분,항목,항목규격,수량,근거\nX-1,가상,,m,노무,궤도공,,1,가상\n")
    real = tmp_path / "pumsem" / "rail"
    real.mkdir(parents=True)
    write(real / "wages_2026.csv", "직종,단가,출처\n궤도공,200000,노임\n보통인부,,노임\n")  # 보통인부는 단가 칸이 빔
    write(real / "pumsem_2026.csv", "코드,공종,규격,단위,구분,항목,항목규격,수량,근거,공구손료율\n"
          "R-1,분기기교환,#8,틀,노무,궤도공,,1,2-2-9,0.02\nR-1,분기기교환,#8,틀,노무,보통인부,,1,2-2-9,0.02\n")
    stds, _ = e.load_standards(root=tmp_path)
    assert set(stds) == {"R-1"}  # 같은 연도면 실자료가 가상 자료보다 우선
    r = stds["R-1"]
    assert r.labor == 200000 and r.expense == 200000 * 0.02  # 항목에 적힌 공구손료율
    assert r.missing == ["보통인부"]  # 빈 단가는 0원이 아니라 단가 없음


def test_machine_fixed_cost_and_fuel_use_without_diesel_price():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import machine_cost_2026 as m

    w = {"건설기계운전사": 280000, "화물차운전사": 240000, "일반기계운전사": 160000}
    rows = {(r["자재"], r["규격"]): r for r in m.compute(w)}
    exc = rows[("굴착기+부착용집게", "0.2㎥")]
    # 손료: 66,538천원×2,085e-7 = 13,873 + 집게 4,942천원×7,435e-7 = 3,674 (원 미만 절사)
    assert exc["손료"] == 13873 + 3674
    assert exc["고정분"] == 13873 + 3674 + 35000  # + 건설기계운전사 280,000÷8
    assert exc["연료(ℓ/hr)"] == 5.8  # 경유 5.0ℓ × (1 + 집게 조합 잡재료 16%), 단가는 곱하지 않음
    assert rows[("레일천공기", "1.49㎾")]["고정분"] == 1007 and rows[("레일천공기", "1.49㎾")]["연료(ℓ/hr)"] == 0


def test_diesel_price_given_at_review_time(tmp_path):
    rail = tmp_path / "pumsem" / "rail"
    rail.mkdir(parents=True)
    write(rail / "wages_2026.csv", "직종,단가,출처\n궤도공,200000,노임\n")
    write(rail / "materials_2026.csv", "자재,규격,단위,단가,구분,출처,연료(ℓ/hr)\n"
          "굴착기,0.2㎥,hr,50000,경비,계산,5.8\n경유,,ℓ,,연료,매주,\n")
    write(rail / "pumsem_2026.csv", "코드,공종,규격,단위,구분,항목,항목규격,수량,근거\n"
          "G-1,자갈철거,,m3,노무,궤도공,,0.1,제1절\nG-1,자갈철거,,m3,경비,굴착기,0.2㎥,0.1,제1절\n")
    stds, info = e.load_standards(root=tmp_path)  # 경유 단가 없음 → 0원으로 넣지 않고 빠진 항목
    assert stds["G-1"].missing == ["경유 단가"] and info["diesel"] is None
    stds, info = e.load_standards(root=tmp_path, diesel=1500)
    g = stds["G-1"]
    assert g.missing == [] and info["diesel_source"] == "검토 시 입력"
    assert g.expense == 20000 * e.TOOL_RATE + 0.1 * 50000 + 0.1 * 5.8 * 1500  # 공구손료 + 장비 고정분 + 연료
    write(rail / "materials_2026.csv", "자재,규격,단위,단가,구분,출처,연료(ℓ/hr)\n"
          "굴착기,0.2㎥,hr,50000,경비,계산,5.8\n경유,,ℓ,1600,연료,매주,\n")
    assert e.load_standards(root=tmp_path)[1]["diesel_source"] == "단가표 기본값"  # 입력이 없으면 단가표 값


def test_building_catalog_is_selected_without_replacing_rail_standards(tmp_path, monkeypatch):
    rail_stds, _ = standards(tmp_path)
    building_root = tmp_path / "pumsem" / "building"
    building_root.mkdir(parents=True)
    write(building_root / "wages_2026.csv", "직종,단가,단위,출처\n방수공,200000,원/일,가상\n")
    write(building_root / "materials_2026.csv", "자재,규격,단위,단가,구분,출처\n"
          "방수재,기본,m2,10000,재료,가상\n")
    write(building_root / "pumsem_2026.csv", "코드,공종,규격,단위,구분,항목,항목규격,수량,근거\n"
          "B-1,도막방수,바닥,m2,노무,방수공,,0.1,가상\n"
          "B-1,도막방수,바닥,m2,재료,방수재,기본,1,가상\n")
    monkeypatch.setattr(e, "estimates_dir", lambda: tmp_path / "est")
    load = e.load_standards
    monkeypatch.setattr(e, "load_standards",
                        lambda year=None, root=None, diesel=None, catalog="rail": load(
                            year, root=tmp_path, diesel=diesel, catalog=catalog))
    quote = write(tmp_path / "building_quote.csv", "품명,규격,단위,수량,단가,금액\n"
                 "도막방수,바닥,m2,2,30600,61200\n")

    res = e.review(quote, "가나건설", catalog="building")
    assert set(rail_stds) == {"T-1", "C-1"}
    assert res["catalog"] == "building"
    assert res["standard"]["catalog_label"] == "건축"
    assert res["standard"]["synthetic"] is False  # pumsem/building은 실제 기준 자리
    assert res["items"][0]["std_name"].startswith("도막방수")
    assert res["items"][0]["verdict"] == "적정"
    history = [json.loads(line) for line in (tmp_path / "est" / "history.jsonl").read_text(encoding="utf-8").splitlines()]
    assert history[0]["catalog"] == "building"


def test_catalog_matching_memory_and_trends_are_isolated(monkeypatch):
    history = [
        {"key": "item", "code": "R-1", "catalog": "rail", "vendor": "가나", "std_name": "철도", "ratio": 1.1},
        {"key": "item", "code": "B-1", "catalog": "building", "vendor": "가나", "std_name": "건축", "ratio": 1.2},
        {"key": "legacy", "code": "R-2", "vendor": "가나", "std_name": "구형 철도 기록", "ratio": 1.05},
    ]
    monkeypatch.setattr(e, "_history", lambda: history)
    assert e.memory("rail") == {"item": "R-1", "legacy": "R-2"}
    assert e.memory("building") == {"item": "B-1"}
    assert {row["code"] for row in e.trends(catalog="rail")} == {"R-1", "R-2"}
    assert {row["code"] for row in e.trends(catalog="building")} == {"B-1"}


def test_real_building_catalog_prices_every_trade_and_matches_examples():
    """실제 2026 표준품셈 타일·방수·칠공사(scripts/pumsem_building_2026.py): 모든 직종에 노임이 있고, 예시 견적의 주요 공종이 매칭된다."""
    from pathlib import Path

    raw = Path(__file__).resolve().parents[1] / "Data" / "raw"
    stds, info = e.load_standards(root=raw, catalog="building")
    assert info["synthetic"] is False and len(stds) >= 100
    labor_missing = {m for s in stds.values() for m in s.missing if m.endswith(("공", "인부"))}
    assert not labor_missing
    assert all(s.basis.startswith("2026 건설공사 표준품셈") for s in stds.values())
    rows = e.read_quote(raw / "synthetic" / "quotes" / "Q03_역사_옥상_방수_보수.xlsx")
    codes = {r["name"]: r["code"] for r in e.review_items(rows, stds)}
    assert codes["우레탄 도막방수"].startswith("BA6-2-1")
    assert codes["실링재 충전"] == "BA6-6-1"


def test_building_catalog_falls_back_to_synthetic(tmp_path):
    from pathlib import Path

    synthetic = Path(__file__).resolve().parents[1] / "Data" / "raw" / "synthetic" / "pumsem_building"
    target = tmp_path / "synthetic" / "pumsem_building"
    target.mkdir(parents=True)
    for f in synthetic.glob("*_2026.csv"):
        (target / f.name).write_bytes(f.read_bytes())
    stds, info = e.load_standards(root=tmp_path, catalog="building")
    assert stds and info["synthetic"] is True


def test_review_endpoint_accepts_catalog_choice(monkeypatch):
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    import app.main as main

    monkeypatch.setattr(main, "get_service", lambda: SimpleNamespace(llm=None))
    monkeypatch.setattr(
        main.estimate, "review",
        lambda path, vendor, tol, llm, year, title, diesel, catalog: {"catalog": catalog},
    )
    quote = "품명,단위,수량,금액\n도막방수,m2,1,100\n".encode("utf-8-sig")
    with TestClient(main.app) as client:
        response = client.post(
            "/estimate/review",
            data={"catalog": "building"},
            files={"file": ("quote.csv", quote, "text/csv")},
        )
    assert response.status_code == 200
    assert response.json() == {"catalog": "building"}
