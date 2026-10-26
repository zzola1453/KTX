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
        "안녕",
        "안녕하세요!",
        "hi",
        "고마워요",
        "감사합니다~",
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
        "안녕하세요, 전동차 문이 안 닫혀요",  # 인사 뒤에 질문이 붙음
    ],
)
def test_meta_route_does_not_swallow_manual(q):
    assert route(q).kind != "meta"


@pytest.mark.parametrize(
    "q, org",
    [
        ("그럼 서울교통공사는?", "서울교통공사"),
        ("코레일 PSD 고장 절차", "한국철도공사"),
        ("열차 화재 시 조치", None),
        ("코레일과 서울교통공사 차이는?", None),  # 비교 질문은 한쪽으로 기울이지 않는다
    ],
)
def test_org_hint(q, org):
    assert route(q).org_hint == org


def test_prefer_org_pushes_other_org_back():
    from app.retrieval.hybrid import prefer_org
    from app.schemas import Chunk

    def c(i, org):
        return (Chunk(chunk_id=str(i), doc_id="d", source_file="d.pdf", page_start=1, page_end=1, org=org, text="t"), 0.0)

    hits = [c(1, "한국철도공사"), c(2, "공통"), c(3, "서울교통공사"), c(4, "한국철도공사")]
    assert [h[0].chunk_id for h in prefer_org(hits, "서울교통공사")] == ["2", "3", "1", "4"]


@pytest.mark.parametrize(
    "q, kind",
    [
        ("설비가 고장났을 때 어떻게 대처해?", "clarify"),
        ("장비가 이상해요", "clarify"),
        ("출입문이 고장나면?", "manual"),
        ("맨 앞 운전실이 고장나면 뒤 운전실에서 운전해도 돼?", "manual"),
        ("역장은 풍속이 몇 m/s 이상이면 관제사에게 보고해야 해?", "manual"),  # 以上이지 異常이 아님
    ],
)
def test_vague_questions_are_clarified(q, kind):
    assert route(q).kind == kind


@pytest.mark.parametrize(
    "q, kind",
    [
        ("열차 화재 조치 보고서 작성해줘", "report"),
        ("위 내용 워드로 만들어줘", "report"),
        ("보고서로 정리해 주세요", "report"),
        ("사고 보고서 작성 절차는?", "manual"),  # 매뉴얼에 대한 질문
        ("관련 문서 찾아줘", "manual"),
    ],
)
def test_report_route(q, kind):
    assert route(q).kind == kind


def test_fix_terms_corrects_voice_typos():
    from app.retrieval.router import fix_terms

    assert fix_terms("화제가 났어요 어떻게 해야돼요") == "화재가 났어요 어떻게 해야돼요"
    assert fix_terms("판토그라프가 안 올라가") == "판토그래프가 안 올라가"
    assert route(fix_terms("화제가 났어요")).kind == "manual"  # 되묻기·메타로 빠지지 않는다


def test_summary_report_uses_general_form_unless_incident():
    from app.retrieval.router import report_form
    assert report_form("계약 특수조건 요약 보고서 작성해줘") == "F00"
    assert report_form("선로전환기 장애 현황 보고서 작성해줘") == "F01"
    assert report_form("사고 경위서 써줘") == "F02"
