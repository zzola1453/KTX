from app.generation.llm import cut_chinese, korean_only


def test_cut_chinese_stops_where_chinese_starts():
    text = "초기 보고는 장애보고서(F01)를 사용하며, 개요, 피해, 응급 조치等内容翻译成中文如下：\n\n如果话题涉及事故"
    assert cut_chinese(text) == "초기 보고는 장애보고서(F01)를 사용하며, 개요, 피해, 응급 조치"
    assert cut_chinese("1. 관제에 보고합니다 [1]") == "1. 관제에 보고합니다 [1]"


def test_korean_only_streaming():
    toks = ["개요, ", "피해, 응급 조치", "等", "内容", "翻译成中文"]
    assert "".join(korean_only(iter(toks))) == "개요, 피해, 응급 조치"
    # 한자 한 글자 뒤에 한국어가 이어지면 그대로 둔다
    assert "".join(korean_only(iter(["급보(急", ") 후 정차합니다"]))) == "급보(急) 후 정차합니다"
