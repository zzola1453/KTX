import logging
import re
from collections.abc import Iterator

from ollama import Client

from app.config import get_settings

log = logging.getLogger(__name__)

# qwen 계열은 한국어로 답하다가 중국어로 넘어가는 일이 있다("…응급 조치等内容翻译成中文如下"). 프롬프트로는 못 막아
# 중국어가 시작되면 거기서 답을 끊는다. 한자 한 글자(인용 원문의 '等' 등)는 넘기고 두 글자 이상 이어지거나 중국어 문장부호면 중국어로 본다.
HAN = re.compile(r"[一-鿿]")
CHINESE = re.compile(r"[一-鿿][^一-鿿가-힣]{0,2}[一-鿿]|[，。：；！？、]")


def cut_chinese(text: str) -> str:
    m = CHINESE.search(text)
    if not m:
        return text
    log.warning("답변이 중국어로 넘어가 잘랐습니다: %r", text[m.start(): m.start() + 40])
    return text[: m.start()].rstrip(" ,，(")


def korean_only(tokens: Iterator[str]) -> Iterator[str]:
    """스트리밍용 cut_chinese. 한자가 섞인 토큰은 뒤를 볼 때까지 잡아 두었다가 중국어면 버리고 끝낸다."""
    held = ""
    for tok in tokens:
        if not held and not HAN.search(tok) and not CHINESE.search(tok):
            yield tok
            continue
        held += tok
        if CHINESE.search(held):
            yield cut_chinese(held)
            return
        tail = HAN.split(held)[-1]
        if len(tail) >= 3:  # 한자 뒤에 한글·기호가 충분히 이어지면 중국어가 아니다
            yield held
            held = ""
    if held:
        yield held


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
        text = res.message.content or ""
        return text if format else cut_chinese(text)  # JSON 출력(근거 선택·채점)은 손대지 않는다

    def stream(self, messages: list[dict]) -> Iterator[str]:
        return korean_only(
            chunk.message.content
            for chunk in self.client.chat(**self._kwargs(messages), stream=True)
            if chunk.message.content
        )
