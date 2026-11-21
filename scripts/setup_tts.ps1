# 브리핑 음성용 MeloTTS 전용 환경(.venv-tts) 설치. 서버 환경과 의존성이 맞지 않아 따로 둔다 (app/briefing/tts.py).
#
#   powershell -ExecutionPolicy Bypass -File scripts\setup_tts.ps1          # GPU(CUDA 12.4)
#   powershell -ExecutionPolicy Bypass -File scripts\setup_tts.ps1 -Cpu     # GPU 없는 서버
#
# 인터넷이 되는 PC에서 실행한다. 내부망 서버로 옮길 때는:
#   1) 이 스크립트로 만든 .venv-tts 폴더를 프로젝트 폴더째 복사 (같은 Python 3.10 경로가 있어야 함), 또는 서버에서 pip 오프라인 설치
#   2) Hugging Face 캐시(%USERPROFILE%\.cache\huggingface\hub)에서 아래 모델 폴더를 같은 위치로 복사
#      models--myshell-ai--MeloTTS-Korean, models--kykim--bert-kor-base,
#      models--bert-base-uncased, models--bert-base-multilingual-uncased, models--tohoku-nlp--bert-base-japanese-v3
#      (MeloTTS가 시작할 때 다른 언어 토크나이저도 읽는다)
#   작업 프로세스(melo_worker.py)는 HF_HUB_OFFLINE=1로 돌아 내부망에서 받으러 나가지 않는다.
param([switch]$Cpu)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$venv = Join-Path $root ".venv-tts"
$py = Join-Path $venv "Scripts\python.exe"

if (-not (Test-Path $py)) {
    py -3.10 -m venv $venv  # MeloTTS는 Python 3.10에서 검증 (3.12는 옛 의존성 설치가 깨짐)
}
& $py -m pip install --upgrade pip
if ($Cpu) {
    & $py -m pip install torch==2.6.0 torchaudio==2.6.0 --index-url https://download.pytorch.org/whl/cpu
} else {
    & $py -m pip install torch==2.6.0 torchaudio==2.6.0 --index-url https://download.pytorch.org/whl/cu124
}
& $py -m pip install "git+https://github.com/myshell-ai/MeloTTS.git@209145371cff8fc3bd60d7be902ea69cbdb7965a"
& $py -m unidic download

# 한국어 발음 변환(g2pkk)은 Windows에서 eunjeon(C++ 빌드 필요)을 찾는다 → mecab-python3 + mecab-ko-dic(빌드된 wheel)로 대신.
# python-mecab-ko는 쓰지 않는다: 패키지 폴더 'mecab'이 mecab-python3의 'MeCab'과 Windows(대소문자 무시)에서 겹쳐 둘 다 깨진다.
& $py -m pip install python-mecab-ko-dic==2.1.1.post2
$site = & $py -c "import sysconfig; print(sysconfig.get_paths()['purelib'])"
Copy-Item (Join-Path $PSScriptRoot "tts_env\eunjeon.py") (Join-Path $site "eunjeon.py") -Force
New-Item -ItemType File -Force (Join-Path $site "eunjeon_mecabrc") | Out-Null

# 모델 받기 + 합성 확인 (여기서만 인터넷 사용)
$env:HF_HUB_OFFLINE = "0"
& $py -c "from melo.api import TTS; m = TTS(language='KR', device='auto'); m.tts_to_file('설치 확인', m.hps.data.spk2id['KR'], 'tts_check.wav', quiet=True); print('MeloTTS 준비 완료')"
Remove-Item tts_check.wav -ErrorAction SilentlyContinue
