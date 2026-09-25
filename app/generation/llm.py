from collections.abc import Iterator

from ollama import Client

from app.config import get_settings


class LLM:
    def __init__(self, client: Client | None = None, model: str | None = None):
        s = get_settings()
        self.client = client or Client(host=s.ollama_url, timeout=600)
        self.model = model or s.llm_model
        self.options = {"temperature": s.llm_temperature, "num_ctx": s.llm_num_ctx}
        self.keep_alive = s.keep_alive

    def _kwargs(self, messages: list[dict]) -> dict:
        # qwen3 등 thinking 모델은 think=False 로 추론 토큰 출력을 끈다 (지원하지 않는 모델은 None)
        think = False if self.model.startswith(("qwen3", "deepseek-r1", "gpt-oss")) else None
        return {
            "model": self.model, "messages": messages, "options": self.options, "think": think,
            "keep_alive": self.keep_alive,
        }

    def chat(self, messages: list[dict], format: dict | str | None = None) -> str:
        """format: JSON 스키마(dict) 또는 'json'을 주면 구조화 출력"""
        res = self.client.chat(**self._kwargs(messages), format=format)
        return res.message.content or ""

    def stream(self, messages: list[dict]) -> Iterator[str]:
        for chunk in self.client.chat(**self._kwargs(messages), stream=True):
            if chunk.message.content:
                yield chunk.message.content
