"""LLM 호출 통계 누적 (Ollama 없이 가짜 client로 검증)."""

from types import SimpleNamespace

from app.generation.llm import LLM


def _res(content, done=True, **stats):
    return SimpleNamespace(message=SimpleNamespace(content=content), done=done, **stats)


class FakeClient:
    def chat(self, stream=False, **kw):
        if stream:
            return iter([_res("가", done=False), _res("나", eval_count=7, eval_duration=100, load_duration=5)])
        return _res("답", prompt_eval_count=30, eval_count=10, eval_duration=200)


def test_chat_stream_통계_누적():
    llm = LLM(client=FakeClient(), model="m")
    assert llm.chat([]) == "답"
    assert "".join(llm.stream([])) == "가나"
    s = llm.stats
    assert s["calls"] == 2
    assert s["eval_count"] == 17 and s["eval_duration"] == 300
    assert s["prompt_eval_count"] == 30 and s["load_duration"] == 5
