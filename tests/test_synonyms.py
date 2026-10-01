import json

from app.retrieval.bm25 import BM25Index, tokenize
from app.retrieval.synonyms import Synonyms
from app.schemas import Chunk

TABLE = {
    "_설명": "무시됨",
    "강풍": ["폭풍우", "풍속"],
    "불/NNG": ["화재"],
    "치이/VV": ["사상 사고"],
    "스크린도어": ["승강장 안전문"],
}


def expanded(q: str, table=TABLE) -> list[str]:
    return Synonyms(table).expand(q, tokenize(q))


def test_단어_확장():
    toks = expanded("강풍이 불 때 운전")
    assert "폭풍우" in toks and "풍속" in toks


def test_품사가_다르면_확장하지_않음():
    # "불 때"의 불은 동사(불다)라 화재로 확장하면 안 된다
    assert "화재" not in expanded("강풍이 불 때 운전")
    assert "화재" in expanded("객실에 불이 났어요")


def test_용언_어간_매칭():
    toks = expanded("사람이 치였어요")
    assert "사상" in toks and "사고" in toks


def test_여러_형태소_키는_띄어쓰기_무관():
    assert "승강장" in expanded("스크린도어가 안 열려요")
    assert "승강장" in expanded("스크린 도어가 안 열려요")
    assert "승강장" not in expanded("스크린에 글자가 안 보여요")


def test_이미_있는_토큰은_중복하지_않음():
    toks = expanded("강풍과 폭풍우")
    assert toks.count("폭풍우") == 1


def test_설명_키와_빈_사전():
    assert Synonyms(TABLE).phrases.get(("_설명",)) is None
    q = "강풍이 불 때"
    assert Synonyms().expand(q, tokenize(q)) == tokenize(q)


def test_사전_파일_없거나_깨지면_확장_없음(tmp_path):
    assert not Synonyms.load(tmp_path / "없음.json").phrases
    bad = tmp_path / "bad.json"
    bad.write_text("{오타", encoding="utf-8")
    assert not Synonyms.load(bad).phrases
    good = tmp_path / "good.json"
    good.write_text(json.dumps(TABLE, ensure_ascii=False), encoding="utf-8")
    assert Synonyms.load(good).phrases


def _chunk(no: str, title: str, text: str) -> Chunk:
    return Chunk(
        chunk_id=f"d:{no}:0", doc_id="d", source_file="d.pdf", page_start=1, page_end=1,
        section_no=no, section_title=title, section_path=f"{no} {title}", text=text,
    )


def test_BM25_검색에_적용():
    chunks = [
        _chunk("1", "폭풍우 발생 시 조치", "전도 주시를 철저히 하며 주의 운전한다."),
        _chunk("2", "화재 발생 시 조치", "승객을 대피시킨다."),
        _chunk("3", "지진 발생 시 조치", "열차를 정차시킨다."),
    ]
    idx = BM25Index(chunks)
    assert idx.search("강풍 오면?", 3) == []  # 사전 없이는 어휘가 안 겹침
    idx.synonyms = Synonyms(TABLE)
    assert idx.search("강풍 오면?", 3)[0][0].section_no == "1"
