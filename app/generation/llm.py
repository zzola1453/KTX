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


# 외부 모델 비교 평가 전용. "gemini:<모델>"·"openai:<모델>"을 주면 OpenAI 호환 API로 부른다.
# 코레일 자료가 외부로 나가므로 공개 교재·가상 자료 평가에만 쓴다(서버 build_service 기본값은 늘 Ollama).
REMOTE = {
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "gemini_api_key"),
    "openai": ("https://api.openai.com/v1", "openai_api_key"),
}


def is_remote(model: str | None) -> bool:
    return bool(model) and model.split(":", 1)[0] in REMOTE


class RemoteLLM:
    """LLM과 같은 chat/stream 인터페이스. 무료 등급 분당 한도(429)는 기다렸다가 다시 부른다."""

    def __init__(self, model: str):
        import httpx

        provider, name = model.split(":", 1)
        base, key_field = REMOTE[provider]
        key = getattr(get_settings(), key_field)
        if not key:
            raise RuntimeError(f".env에 {key_field.upper()}가 없습니다")
        self.model, self.name, self.provider = model, name, provider
        self.http = httpx.Client(base_url=base, headers={"Authorization": f"Bearer {key}"}, timeout=90)
        self.temperature = get_settings().llm_temperature
        self.client = None  # 사진 설명·warm-up 등 Ollama 전용 기능은 쓰지 않는다
        self.usage = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0}

    def _post(self, body: dict) -> str:
        import time

        import httpx

        for attempt in range(8):
            try:
                r = self.http.post("/chat/completions", json=body)
            except (httpx.TimeoutException, httpx.TransportError) as e:  # 서버가 붐비면 응답 없이 끊긴다
                log.warning("%s %s, 다시 시도", self.model, type(e).__name__)
                time.sleep(5)
                continue
            if r.status_code == 429 and "per day" in r.text:  # 하루 한도는 기다려도 안 풀린다
                raise RuntimeError(f"{self.model} 하루 호출 한도를 다 썼습니다: {r.text[:300]}")
            if r.status_code in (429, 500, 503):
                wait = min(60, 5 * 2**attempt)
                log.warning("%s %s, %d초 뒤 재시도", self.model, r.status_code, wait)
                time.sleep(wait)
                continue
            r.raise_for_status()
            data = r.json()
            u = data.get("usage") or {}
            self.usage["calls"] += 1
            self.usage["prompt_tokens"] += u.get("prompt_tokens", 0)
            self.usage["completion_tokens"] += u.get("completion_tokens", 0)
            return data["choices"][0]["message"].get("content") or ""
        raise RuntimeError(f"{self.model} 호출이 8번 모두 실패했습니다")

    def chat(self, messages: list[dict], format: dict | str | None = None) -> str:
        body: dict = {"model": self.name, "messages": messages, "temperature": self.temperature}
        if self.provider == "gemini":
            body["reasoning_effort"] = "low"  # 생각 토큰을 줄여 무료 한도·지연을 아낀다
        if isinstance(format, dict):
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "out", "schema": format}}
        elif format:
            body["response_format"] = {"type": "json_object"}
        text = self._post(body)
        return text if format else cut_chinese(text)

    def stream(self, messages: list[dict]) -> Iterator[str]:
        yield self.chat(messages)
