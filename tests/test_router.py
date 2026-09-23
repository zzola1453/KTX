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


@pytest.mark.parametrize(
    "q",
    [
        "너는 어떤 챗봇이야?",
        "넌 뭐야",
        "이 챗봇 뭐임?",
        "당신은 누구인가요",
        "코레일챗 소개해줘",
        "뭘 물어볼 수 있어?",
        "이 시스템 사용법 알려줘",
        "너 기능이 뭐니",
    ],
)
def test_meta_route(q):
    assert route(q).kind == "meta"


@pytest.mark.parametrize(
    "q",
    [
        "이 시스템 고장나면 어떻게 해?",   # '고장' → 현장 질문
        "터널 안에서 열차가 정지하면?",     # '터널'의 '너'에 걸리면 안 됨
        "열차 방호는 누가 해?",            # '누구' 의도지만 도메인 어휘 있음
        "기관사가 할 수 있는 조치는?",      # '할 수 있' 의도지만 도메인 어휘 있음
        "승강장 안전문 정체 확인 방법",
        "화재 시 너무 연기가 심하면?",      # '너무'의 '너'
    ],
)
def test_meta_route_does_not_swallow_manual(q):
    assert route(q).kind != "meta"
