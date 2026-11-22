"""음성 합성. 엔진은 wav 파일 하나를 쓰기만 하면 된다 (TTS_ENGINE).

- melo: MeloTTS 한국어(로컬 신경망, MIT). 의존성이 서버 환경과 맞지 않아 TTS 전용 환경(.venv-tts)의 파이썬으로
  melo_worker.py를 띄워 두고 문장을 넘긴다. 전용 환경이 없으면 sapi로 넘어간다. 설치: scripts/setup_tts.ps1
- typecast: 타입캐스트 클라우드 API. 문장이 외부로 나가고 인터넷이 필요하다(사내망 서버 불가). 실패하면 sapi.
- sapi: Windows 내장 음성(SAPI5, 'Microsoft Heami') — 설치 없이 돌지만 억양이 기계적이다.
"""

import json
import logging
import re
import subprocess
import threading
import wave
from pathlib import Path

from app.config import get_settings

log = logging.getLogger(__name__)
_lock = threading.Lock()  # SAPI 엔진은 스레드 안전하지 않다


def _sapi_ok() -> bool:
    try:
        import pyttsx3  # noqa: F401
    except ImportError:
        return False
    return True


_warned = False


def engine() -> str:
    """실제로 쓸 엔진. melo 전용 환경이 없으면 sapi."""
    global _warned
    s = get_settings()
    if s.tts_engine == "typecast" and s.typecast_api_key:
        return "typecast"
    if s.tts_engine == "melo" and s.tts_python.exists():
        return "melo"
    if s.tts_engine == "melo" and not _warned:  # 문장마다 불리므로 한 번만 (영상 하나에 경고가 수십 줄 찍혔다)
        _warned = True
        log.warning("MeloTTS 전용 환경이 없어 Windows 음성으로 대신합니다: %s", s.tts_python)
    return "sapi"


def tts_available() -> bool:
    return engine() in ("melo", "typecast") or _sapi_ok()


def _typecast(text: str, out: Path) -> None:
    """타입캐스트 API → wav. 429(요청 과다)는 잠깐 쉬고 두 번까지 다시."""
    import time

    import httpx

    s = get_settings()
    body = {"voice_id": s.typecast_voice_id, "text": text, "model": s.typecast_model, "language": "kor",
            "prompt": {"emotion_preset": s.typecast_emotion, "emotion_intensity": 1},
            "output": {"volume": 100, "audio_pitch": 0, "audio_tempo": s.typecast_tempo, "audio_format": "wav"}}
    for attempt in range(3):
        r = httpx.post("https://api.typecast.ai/v1/text-to-speech", headers={"X-API-KEY": s.typecast_api_key},
                       json=body, timeout=60)
        if r.status_code == 429 and attempt < 2:
            time.sleep(2 * (attempt + 1))
            continue
        if r.status_code != 200:
            raise RuntimeError(f"타입캐스트 실패 {r.status_code}: {r.text[:200]}")
        out.write_bytes(r.content)
        return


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


class _Melo:
    """melo_worker.py 프로세스 하나를 띄워 두고 한 줄씩 주고받는다. 죽으면 다음 요청 때 다시 띄운다."""

    def __init__(self):
        self.proc: subprocess.Popen | None = None
        self.lock = threading.Lock()

    def _start(self) -> None:
        s = get_settings()
        worker = Path(__file__).with_name("melo_worker.py")
        self.proc = subprocess.Popen(
            [str(s.tts_python), str(worker), s.tts_device], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding="utf-8", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        ready = self.proc.stdout.readline()
        if '"ready"' not in ready:
            self.close()
            raise RuntimeError(f"MeloTTS 작업 프로세스 시작 실패: {ready.strip() or '응답 없음'}")

    def say(self, text: str, out: Path) -> None:
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                self._start()
            req = {"text": text, "out": str(out), "speed": get_settings().tts_speed}
            try:
                # ASCII(\uXXXX)로 보낸다: Windows에서 작업 프로세스의 표준입력은 cp949로 읽혀 UTF-8 한국어가 깨진다
                self.proc.stdin.write(json.dumps(req) + "\n")
                self.proc.stdin.flush()
                res = json.loads(self.proc.stdout.readline() or "{}")
            except (OSError, ValueError) as e:
                self.close()
                raise RuntimeError(f"MeloTTS 작업 프로세스 오류: {e}") from e
            if not res.get("ok"):
                raise RuntimeError(f"MeloTTS 합성 실패: {res.get('error', '응답 없음')}")

    def close(self) -> None:
        if self.proc is not None:
            self.proc.kill()
            self.proc = None


_melo = _Melo()


def warm_up() -> None:
    """서버 시작 때 모델을 미리 올려 첫 브리핑이 느리지 않게 (melo만 해당)."""
    if engine() == "melo":
        with _melo.lock:
            if _melo.proc is None:
                _melo._start()


def synthesize(text: str, out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    text = speakable(text)
    if engine() == "typecast":
        try:
            _typecast(text, out)
        except Exception as e:  # noqa: BLE001 — 인터넷·한도·키 문제여도 음성 자료는 나오게
            log.warning("타입캐스트 실패(%s) — Windows 음성으로 대신합니다", e)
            _sapi(text, out)
    elif engine() == "melo":
        try:
            _melo.say(text, out)
        except RuntimeError as e:  # 신경망 TTS가 실패해도 음성 자료는 나오게
            log.warning("%s — Windows 음성으로 대신합니다", e)
            _sapi(text, out)
    else:
        _sapi(text, out)
    if not out.exists() or out.stat().st_size < 100:
        raise RuntimeError("음성 파일이 만들어지지 않았습니다")
    return out


def wav_seconds(path: Path) -> float:
    with wave.open(str(path)) as w:
        return w.getnframes() / float(w.getframerate())


def _match_format(path: Path, params) -> Path:
    with wave.open(str(path)) as w:
        p = w.getparams()
    if (p.framerate, p.sampwidth, p.nchannels) == (params.framerate, params.sampwidth, params.nchannels):
        return path
    from app.briefing.video import ffmpeg_exe

    out = path.with_name(path.stem + "_fmt.wav")
    subprocess.run([ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(path), "-ar", str(params.framerate),
                    "-ac", str(params.nchannels), "-sample_fmt", "s16", str(out)], check=True)
    return out


def concat_wavs(parts: list[Path], out: Path, gap: float | list[float] = 0.6) -> Path:
    """wav들을 이어 붙인다. 형식이 다른 조각(melo 실패 후 sapi로 만든 것)은 첫 조각 형식으로 맞춘다.

    gap이 숫자면 조각 사이에만 그만큼 무음, 목록이면 조각마다 뒤에 붙일 무음(마지막 조각 뒤 포함 — 영상 끝 여백).
    """
    with wave.open(str(parts[0])) as w:
        params = w.getparams()
    gaps = gap if isinstance(gap, list) else [gap] * (len(parts) - 1) + [0.0]
    frame = params.sampwidth * params.nchannels
    with wave.open(str(out), "wb") as o:
        o.setparams(params)
        for p, g in zip(parts, gaps):
            src = _match_format(p, params)
            with wave.open(str(src)) as w:
                o.writeframes(w.readframes(w.getnframes()))
            if src != p:
                src.unlink(missing_ok=True)
            o.writeframes(b"\x00" * int(params.framerate * g) * frame)
    return out
