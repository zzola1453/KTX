"""MeloTTS 작업 프로세스. 서버(app/briefing/tts.py)가 TTS 전용 환경(.venv-tts, Python 3.10)의 파이썬으로 띄운다.

MeloTTS는 의존성(옛 transformers·mecab 등)이 서버 환경과 맞지 않아 따로 둔다. 이 파일은 app 패키지를 import하지 않는다.
프로토콜: 표준입력으로 한 줄에 JSON {"text", "out", "speed"} → 표준출력으로 한 줄 {"ok": true} 또는 {"ok": false, "error"}.
모델은 처음 한 번만 올리고 프로세스가 살아 있는 동안 재사용한다.
"""

import json
import os
import sys


def main() -> None:
    os.environ.setdefault("HF_HUB_OFFLINE", "1")  # 모델은 설치 때 받아 둔다. 내부망에서 받으러 나가지 않게
    device = sys.argv[1] if len(sys.argv) > 1 else "auto"
    sys.stdin.reconfigure(encoding="utf-8")  # Windows 기본(cp949)으로 읽으면 한국어가 깨진다. 서버는 ASCII로도 보낸다
    out = sys.stdout
    sys.stdout = sys.stderr  # 라이브러리가 찍는 진행 표시가 프로토콜 줄과 섞이지 않게

    from melo.api import TTS

    model = TTS(language="KR", device=device)
    speaker = model.hps.data.spk2id["KR"]
    print(json.dumps({"ready": True}), file=out, flush=True)

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            model.tts_to_file(req["text"], speaker, req["out"], speed=float(req.get("speed", 1.0)), quiet=True)
            print(json.dumps({"ok": True}), file=out, flush=True)
        except Exception as e:  # noqa: BLE001 — 한 문장 실패로 프로세스를 죽이지 않는다
            print(json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"}), file=out, flush=True)


if __name__ == "__main__":
    main()
