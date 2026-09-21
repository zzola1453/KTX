import pytest

from app.retrieval.router import route


@pytest.mark.parametrize(
    "q,codes",
    [
        ("LG 에어컨 CH05 에러", ["CH05"]),
        ("보일러 E-12 뜨는데 어떻게 해요", ["E-12"]),
        ("에러코드 05 떴어요", ["05"]),
        ("냉동기 알람 : 21", ["21"]),
    ],
)
def test_error_code_route(q, codes):
    r = route(q)
    assert r.kind == "error_code"
    assert r.error_codes == codes
    assert r.sparse_weight > r.dense_weight  # 코드 질의는 키워드 검색 비중을 높임


@pytest.mark.parametrize("q", ["열차 화재 시 조치", "PSD 장애 시 취급 요령", "KTX 기관사 안전 수칙", "지진 5.0 이상"])
def test_manual_route(q):
    assert route(q).kind == "manual"


def test_filters():
    assert route("화재", org="서울교통공사").conditions == {"org": "서울교통공사"}
    r = route("CH05", has_error_code_docs=True)
    assert r.conditions == {"doc_type": "error_code"}
