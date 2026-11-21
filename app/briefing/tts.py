"""음성 합성. 기본은 Windows 내장 음성(SAPI5, 'Microsoft Heami' 한국어) — 설치 없이 사내망 Windows 서버에서 돈다.

다른 엔진(로컬 신경망 TTS 등)은 synthesize()에 분기를 더하면 된다. 엔진은 wav 파일 하나를 쓰기만 하면 된다.
"""

import logging
import re
import threading
import wave
from pathlib import Path

from app.config import get_settings

log = logging.getLogger(__name__)
_lock = threading.Lock()  # SAPI 엔진은 스레드 안전하지 않다


def tts_available() -> bool:
    s = get_settings()
    if s.tts_engine == "sapi":
        try:
            import pyttsx3  # noqa: F401
        except ImportError:
            return False
        return True
    return False


_SINO = "영일이삼사오육칠팔구"
_NATIVE = {1: "한", 2: "두", 3: "세", 4: "네", 5: "다섯", 6: "여섯", 7: "일곱", 8: "여덟", 9: "아홉", 10: "열", 20: "스물"}
_ORDINAL = ["", "첫째", "둘째", "셋째", "넷째", "다섯째", "여섯째", "일곱째", "여덟째", "아홉째", "열째"]
# 고유어로 세는 단위 (두 명, 세 개). 나머지(층·인·조·번·호·m·kg·%)는 한자어(이 층, 이 인 일 조)
NATIVE_UNIT_RE = r"(?:명|개|시(?!간|공|설|행|험|작|청|방)|가지|군데|대|번(?!째|지|호|출|선|홈)|살|곳|차례)"
# 영문 낱말·약어 읽기. 자주 나오는 것만 두고, 나머지 대문자 약어는 알파벳 한 글자씩 읽는다
EN_WORDS = {"off": "오프", "on": "온", "ON": "온", "OFF": "오프", "TBM": "티비엠", "MSDS": "엠에스디에스", "LED": "엘이디",
            "MCC": "엠씨씨", "CCTV": "씨씨티비", "PVC": "피브이씨", "kg": "킬로그램", "mm": "밀리미터", "cm": "센티미터",
            "m": "미터", "V": "볼트", "kV": "킬로볼트", "%": "퍼센트"}
_ALPHA = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "에이 비 씨 디 이 에프 지 에이치 아이 제이 케이 엘 엠 엔 오 피 큐 알 에스 티 유 브이 더블유 엑스 와이 지".split()))


def sino(n: int) -> str:
    """한자어 수 읽기 (0~9999). 일십·일백·일천에서 '일'은 뺀다."""
    if n == 0:
        return "영"
    out = ""
    for unit, name in ((1000, "천"), (100, "백"), (10, "십"), (1, "")):
        d, n = divmod(n, unit)
        if d:
            out += ("" if d == 1 and name else _SINO[d]) + name
    return out


def native(n: int) -> str:
    if n in _NATIVE:
        return _NATIVE[n]
    if 10 < n < 30:
        return ("열" if n < 20 else "스물") + _NATIVE[n % 10]  # 열두, 스물세
    return sino(n)


def _num(m: re.Match) -> str:
    digits, unit = m[1], m["nat"] or m["other"] or ""
    n = int(digits)
    if len(digits) > 4:
        return " ".join(_SINO[int(c)] for c in digits) + unit  # 전화·관리번호 같은 긴 숫자는 한 자씩
    if m["nat"] and n < 30:
        return native(n) + " " + unit
    return sino(n) + unit


def speakable(text: str) -> str:
    """음성 엔진에 넘기기 전 읽기 좋은 말로: 기호·괄호·약어·숫자를 풀어 쓴다."""
    text = re.sub(r"[*#`>\[\]]", "", text)
    text = re.sub(r"\(\s*(?:건축|설비|공통|사무|승강)-[\d,\s]+\)", "", text)  # (건축-1) 근거 표시
    text = re.sub(r"\([^()]*\)", "", text)  # 괄호는 보충 설명(부산역(위생,배관), 안전대(안전그네))이라 뺀다
    text = re.sub(r"(건축|설비|공통|사무|승강)-(\d+)", lambda m: f"{m[1]} {sino(int(m[2]))}번", text)
    text = re.sub(r"^\s*(\d{1,2})\s*번째\s*[,.]?", lambda m: _ORDINAL[int(m[1])] + "," if int(m[1]) <= 10 else m[0], text)
    text = re.sub(r"(\d)\s+(?=[가-힣])", r"\1", text)  # '1 번출' → '1번출'
    text = re.sub(r"(\d{1,2})번째", lambda m: ("첫" if m[1] == "1" else native(int(m[1]))) + " 번째", text)
    text = re.sub(r"[;；]", ". ", text)
    text = re.sub(r"(?<=[가-힣])\s*[/]\s*(?=[가-힣])", ", ", text)  # 급수/배수 → 급수, 배수
    text = re.sub(r"(\d+)\s*(kV|kg|mm|cm|m|V|%)(?![A-Za-z])", lambda m: f"{m[1]} {EN_WORDS[m[2]]}", text)
    text = re.sub(r"(\d+)(?:,(\d{3}))+", lambda m: m[0].replace(",", ""), text)  # 1,000 → 1000
    text = re.sub(r"(\d+)\s*(?:(?P<nat>" + NATIVE_UNIT_RE + r")|(?P<other>[가-힣]?))", _num, text)
    text = re.sub(r"[A-Za-z]+", lambda m: EN_WORDS.get(m[0]) or (
        "".join(_ALPHA[c] for c in m[0]) if m[0].isupper() and len(m[0]) <= 5 else m[0]), text)
    text = re.sub(r"\s*([,.!?])\s*", r"\1 ", text)
    text = re.sub(r"([,.])\s*(?=[,.])", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _sapi(text: str, out: Path) -> None:
    import pyttsx3

    s = get_settings()
    with _lock:
        try:  # 백그라운드 스레드에서는 COM 초기화가 필요하다
            import comtypes

            comtypes.CoInitialize()
        except (ImportError, OSError):
            pass
        engine = pyttsx3.init("sapi5")
        try:
            for v in engine.getProperty("voices"):
                if s.tts_voice.lower() in (v.name or "").lower():
                    engine.setProperty("voice", v.id)
                    break
            engine.setProperty("rate", s.tts_rate)
            engine.save_to_file(text, str(out))
            engine.runAndWait()
        finally:
            engine.stop()


def synthesize(text: str, out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    engine = get_settings().tts_engine
    if engine == "sapi":
        _sapi(speakable(text), out)
    else:
        raise ValueError(f"알 수 없는 TTS 엔진: {engine}")
    if not out.exists() or out.stat().st_size < 100:
        raise RuntimeError("음성 파일이 만들어지지 않았습니다")
    return out


def wav_seconds(path: Path) -> float:
    with wave.open(str(path)) as w:
        return w.getnframes() / float(w.getframerate())


def concat_wavs(parts: list[Path], out: Path, gap: float = 0.6) -> Path:
    """같은 형식 wav들을 사이에 gap초 무음을 두고 이어 붙인다 (SAPI 출력은 모두 같은 형식)."""
    with wave.open(str(parts[0])) as w:
        params = w.getparams()
    silence = b"\x00" * int(params.framerate * gap) * params.sampwidth * params.nchannels
    with wave.open(str(out), "wb") as o:
        o.setparams(params)
        for i, p in enumerate(parts):
            with wave.open(str(p)) as w:
                o.writeframes(w.readframes(w.getnframes()))
            if i < len(parts) - 1:
                o.writeframes(silence)
    return out
