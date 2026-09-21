from app.ingest.chunker import SectionTracker, build_sections, chunk_pages
from app.ingest.cleaner import join_lines
from app.ingest.loader import Block, Page

H = 842.0


def page(n: int, *blocks: tuple[float, str], label: str | None = None) -> Page:
    bs = [Block(90, y, 520, y + 10, t) for y, t in blocks]
    return Page(n, H, bs, label)


def test_join_lines_restores_korean_wraps():
    # 줄 끝 공백 = 단어 경계, 공백 없음 = 단어 중간
    assert join_lines("통계적으로 \n발생 확률") == "통계적으로 발생 확률"
    assert join_lines("화재 발\n생 정도") == "화재 발생 정도"


def test_tracker_rejects_regressions_and_inline_numbers():
    t = SectionTracker({1: "인적 오류", 2: "이례 상황"})
    assert t.accept((1, 1))
    t.enter((1, 1), "개요")
    assert t.accept((1, 1, 1))
    t.enter((1, 1, 1), "이해")
    assert not t.accept((5, 0))  # 본문 속 '5.0 이상의 지진'
    assert not t.accept((1, 0))  # 역행
    assert t.accept((2, 1))  # 다음 장
    assert not t.accept((2, 1, 1, 1))  # 새 장은 x.y 부터 시작해야 함
    t2 = SectionTracker({})
    t2.enter((1, 2), "x")
    assert not t2.accept((2, 3, 1))


def test_sections_paths_org_and_noise():
    pages = [
        page(1, (100, "목차"), (200, "1장    인적 오류\t\n1-1\n"), (220, "2장    이례 상황\t\n2-1\n")),
        page(2, (71, "비상시 조치"), (108, "2.1 기관사 안전 수칙"), (130, "안전 수칙 본문."), (784, "·2-2"), label="2-2"),
        page(3, (71, "비상시 조치"), (108, "2.4.2 한국철도공사 열차 방호"), (130, "(1) 정지 수신호 방호"),
             (150, "는 이렇게 한다."), (784, "2-3·"), label="2-3"),
        page(4, (71, "비상시 조치"), (108, "2.4.2.1 열차 방호의 종류"), (130, "(1) 제1종 방호."), (784, "·2-4"), label="2-4"),
    ]
    secs = build_sections(pages)
    assert [s.title for s in secs] == ["기관사 안전 수칙", "한국철도공사 열차 방호", "열차 방호의 종류"]
    assert secs[0].path == "2장 이례 상황 > 2.1 기관사 안전 수칙"
    assert secs[2].org == "한국철도공사"  # 상위 섹션 제목에서 상속
    # 머리글 '비상시 조치'와 쪽번호는 본문에 없어야 함
    all_text = " ".join(p[0] for s in secs for p in s.paragraphs)
    assert "비상시 조치" not in all_text and "2-3" not in all_text
    # 항목 기호 없는 블록은 앞 문단에 이어 붙음
    assert secs[1].paragraphs[0][0] == "(1) 정지 수신호 방호는 이렇게 한다."

    chunks = chunk_pages(pages, "doc", "doc.pdf")
    assert chunks[2].chunk_id == "doc:2.4.2.1:0"
    assert chunks[2].page_label == "2-4"
    assert chunks[2].embed_text().startswith("2장 이례 상황 > 2.4.2 한국철도공사 열차 방호 > 2.4.2.1")
