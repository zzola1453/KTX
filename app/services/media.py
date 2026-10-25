"""현장 사진 설명(A5, Ollama 비전 모델)과 음성 받아쓰기(A3, faster-whisper). 둘 다 선택 기능이라 없으면 조용히 빠진다."""

import io
import logging
import threading

from app.config import get_settings

log = logging.getLogger(__name__)
PHOTO_PROMPT = "철도 설비 사진: 보이는 설비·부품·이상 징후를 한 문장으로 한국어로 설명하세요."
PHOTO_FAIL = "사진을 분석하지 못해(서버에 사진 분석 모델 미설치 등) 글로만 검색했습니다. 사진 속 설비와 증상을 글로 적어 주시면 더 정확합니다."


def describe_image(client, data_url: str) -> str:
    """data URL(또는 base64) 사진을 VLM으로 한 문장 설명. 실패하면 예외 (호출 쪽에서 경고로 바꾼다)."""
    b64 = data_url.split(",", 1)[1] if data_url.startswith("data:") else data_url
    s = get_settings()
    res = client.chat(
        model=s.vlm_model,
        messages=[{"role": "user", "content": PHOTO_PROMPT, "images": [b64]}],
        options={"temperature": 0},
        think=False if s.vlm_model.startswith("qwen3") else None,  # qwen3.5:9b는 답변 모델 겸 비전 모델
        keep_alive=s.keep_alive,
    )
    text = (res.message.content or "").strip().splitlines()
    if not text:
        raise ValueError("빈 사진 설명")
    return text[0][:200]


# Whisper에 앞 문맥으로 주는 현장 용어. 발음이 같은 일반어(화제, 제동→재동 등) 대신 설비 용어로 받아쓰게 한다.
# 질문 꼴의 구절("조치 방법", "닫히지 않음")을 넣으면 "좋지 방법", "다치지"로 받아쓰는 일이 준다. TTS 8문장 CER 0.086 → 0.051.
STT_PROMPT = (
    "철도 설비 고장 조치 질문입니다. 조치 방법, 조치 절차, 화재 발생, 연기, 판토그래프 하강, 전차선 단선, "
    "선로전환기 전환 불능, 승강장 안전문이 닫히지 않음, 스크린도어, 출입문, 제동 불완해, 주차단기(VCB), "
    "승강기 갇힘, 에스컬레이터, 단전, 관제 보고, 고장코드 DR201."
)
_whisper = None
_whisper_lock = threading.Lock()


def stt_available() -> bool:
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        return False
    return True


def transcribe(audio: bytes) -> str:
    global _whisper
    from faster_whisper import WhisperModel, decode_audio

    with _whisper_lock:  # ponytail: 모델 하나를 잠가 한 번에 한 건씩. 동시 사용이 많으면 워커 분리
        if _whisper is None:
            _whisper = WhisperModel(get_settings().stt_model, device="cpu", compute_type="int8")
        wav = decode_audio(io.BytesIO(audio))
        peak = float(abs(wav).max()) if len(wav) else 0.0
        log.info("STT 입력 %.1f초, 최대 음량 %.3f (0.01 미만이면 마이크 입력이 거의 무음)", len(wav) / 16000, peak)
        segments, _ = _whisper.transcribe(wav, language="ko", vad_filter=True, initial_prompt=STT_PROMPT)
        text = "".join(s.text for s in segments).strip()
        if not text and peak >= 0.01:
            # 노트북 내장 마이크처럼 소리가 작으면 VAD가 말소리까지 전부 무음으로 잘라낸다 → 필터 없이 한 번 더
            segments, _ = _whisper.transcribe(
                wav, language="ko", vad_filter=False, no_speech_threshold=0.8, initial_prompt=STT_PROMPT
            )
            text = "".join(s.text for s in segments).strip()
        return text
