# 내부망 오프라인 설치 (Windows)

[README로 돌아가기](../README.md) · [팀 GPU PC 자동 배포](DEPLOY.md)

> 빠른 순서만 보려면: 묶음 만들기 [scripts/offline/README.md](../scripts/offline/README.md) · 내부망 PC 설치 [scripts/offline/INSTALL.md](../scripts/offline/INSTALL.md)(묶음 안에 `설치방법.md`로 들어감) · 이 PC에 바로 설치 [scripts/offline/INSTALL_LOCAL.md](../scripts/offline/INSTALL_LOCAL.md)

코레일 내부망 서버는 인터넷이 안 되므로 `pip install`·`ollama pull`·`docker pull`을 쓸 수 없습니다. 그래서 **인터넷이 되는 Windows PC에서 묶음 폴더를 만들고**, 그 폴더를 서버로 옮긴 뒤 **스크립트 하나로 설치**합니다. 갱신할 때도 같은 방법을 씁니다.

```
[인터넷 PC]  scripts\offline\pack.ps1  →  dist\ktx-offline-<커밋>\   ──USB·내부 공유──▶  [내부망 서버]  install.ps1
```

| 묶음에 들어가는 것 | 서버에 설치되는 곳 |
| --- | --- |
| 소스 (`git archive`, 커밋 기준) | `C:\ktx` |
| 파이썬 3.12 (nuget 패키지: 압축만 풀면 됨, 레지스트리·관리자 권한 불필요) | `C:\ktx\tools\python` → `C:\ktx\.venv` |
| 파이썬 패키지 wheel (`.[briefing]`, 같은 파이썬으로 빌드) | `.venv` |
| Qdrant Windows 실행 파일 (`docker-compose.yml`과 같은 버전) | `C:\ktx\tools\qdrant` (저장소 `tools\qdrant\storage`). Docker 불필요 |
| Ollama 설치 파일 (만드는 PC와 같은 버전) + 모델 파일(manifest·blob) | `%LOCALAPPDATA%\Programs\Ollama`, `%USERPROFILE%\.ollama\models` |
| `.env` (`-EnvFile`, 없으면 `.env.example`) | 처음 설치할 때만 `C:\ktx\.env` |
| (선택 `-WithTts`) MeloTTS 전용 환경 + Hugging Face 모델 | `C:\ktx\.venv-tts`, `tools\python-tts` |
| (선택 `-KorailData`) 브리핑용 코레일 자료. 보통은 묶지 않고 설치 후 안전교육 화면에서 올림 | `C:\ktx\Data\코레일 자료` |

## 1. 묶음 만들기 (인터넷 되는 Windows PC)

필요한 것: git, Ollama(Windows), 이 저장소. 파이썬은 묶음에 넣을 것을 받아서 쓰므로 따로 없어도 됩니다.

저장소 없이 `scripts\offline` 폴더만 복사해 와도 됩니다. 그 폴더의 `pack.ps1`을 실행하면 GitHub에서 저장소를 임시 폴더로 받아(`-Repo`로 주소 변경, `-Ref`로 브랜치·커밋 지정) 묶고, 묶음은 **실행한 위치**에 `ktx-offline-<커밋>`으로 만들어집니다. `-EnvFile` 같은 상대 경로도 실행한 위치 기준입니다. 이때는 git이 필요하고, `-WithTts`는 쓸 수 없습니다(저장소 안에서 만든 `.venv-tts`가 필요).

```powershell
cd D:\offline
powershell -ExecutionPolicy Bypass -File .\pack.ps1 -EnvFile .env.server
```

저장소 안에서는 아래처럼 실행합니다(묶음은 `dist\ktx-offline-<커밋>`).

```powershell
cd <KTX 폴더 경로>   # 예: D:\github\KTX
# 서버에서 쓸 .env를 먼저 정한다 (모델 이름을 여기서 읽어 그 모델만 담음)
powershell -ExecutionPolicy Bypass -File scripts\offline\pack.ps1 -EnvFile .env.server
```

| 옵션 | 뜻 |
| --- | --- |
| `-EnvFile <파일>` | 서버에 깔 `.env`. 안 주면 `scripts\offline\env.server`(채팅·브리핑·현장 사진 모두 `qwen3.5:9b`, 모델은 `bge-m3`와 둘만 담김)를 씀. `EMBED_MODEL`·`LLM_MODEL`·`BRIEFING_VLM_MODEL`·`BRIEFING_LLM_MODEL`(+ 적었으면 `VLM_MODEL`)을 읽어 그 모델을 담는다. 없으면 `.env.example`과 기본값(bge-m3, qwen2.5:14b, qwen3.5:9b) |
| `-Models a,b,c` | 모델 목록을 직접 지정 (예: GPU 8GB 서버면 `bge-m3,qwen2.5:7b,qwen3.5:9b`) |
| `-WithTts` | MeloTTS 음성까지 담는다. 먼저 이 PC에서 `scripts\setup_tts.ps1`로 `.venv-tts`를 만들고 합성 확인까지 끝나 있어야 함. 서버 GPU가 없으면 `setup_tts.ps1 -Cpu`로 만든 환경을 담을 것. 안 담으면 Windows 음성(Heami)으로 대신 |
| `-KorailData "Data\코레일 자료"` | 브리핑 자료를 함께 담는다. 보통은 필요 없음: 설치 후 사업소가 안전교육 화면의 '위험성평가 자료'에서 직접 올림. 미리 넣어 보내야 할 때만 쓰고, **묶음을 외부로 보내지 말 것** |
| `-OllamaModels <폴더>` | Ollama 모델 폴더. Ollama를 WSL에서 돌린다면 `\\wsl.localhost\Ubuntu\usr\share\ollama\.ollama\models`처럼 지정 |
| `-NoPull` | `ollama pull`을 건너뛰고 이미 받아 둔 모델만 담음 |
| `-Extras briefing` | pip extras. 음성 입력까지 쓰려면 `briefing,stt` (단, faster-whisper 모델은 따로 옮겨야 함, 아래 참고) |

크기는 모델에 따라 다르며 대략 15~25GB입니다. 모델 파일 하나가 4GB를 넘으므로 **USB는 exFAT 또는 NTFS**여야 합니다(FAT32 불가).

## 2. 서버에 설치 (내부망 PC)

준비: x64 Windows 10/11(Server 2016 이상), RAM 16GB 이상, Visual C++ 2015-2022 런타임(`vcruntime140.dll`, 없으면 Qdrant가 안 뜸 — `pack.ps1`이 담지 않으므로 `vc_redist.x64.exe`를 따로 가져감), 묶음 크기의 약 2배 디스크 여유. NVIDIA GPU가 없으면 CPU로 돎(느림). 관리자 권한은 필요 없습니다. 그래픽카드별 모델·설정은 [INSTALL.md 0번](../scripts/offline/INSTALL.md#0-설치할-pc-확인하기-묶음-만들기-전에). 이미 깔린 Ollama가 묶음보다 오래된 버전이면 `install.ps1`이 업데이트하지 않으므로 묶음의 `installers\OllamaSetup.exe`를 먼저 실행.

```powershell
powershell -ExecutionPolicy Bypass -File D:\ktx-offline-xxxxxxx\install.ps1
# 다른 PC에서 접속하도록 방화벽 열기 (관리자 PowerShell에서 한 번)
powershell -ExecutionPolicy Bypass -File D:\ktx-offline-xxxxxxx\install.ps1 -OpenFirewall
```

`install.ps1`이 하는 일: 서버 끄기 → 소스 교체 → 파이썬·패키지 설치 → Qdrant 띄우기 → Ollama 설치(없을 때)·모델 복사·확인 → `.env` → (음성 환경) → 색인 → 작업 스케줄러 `KTX-Server` 등록·시작 → `/health`에서 Qdrant·Ollama가 ok이고 `commit`이 묶음 커밋인지 확인 → 접속 주소 출력.

| 옵션 | 뜻 |
| --- | --- |
| `-InstallDir D:\ktx` | 설치 폴더 (기본 `C:\ktx`) |
| `-OpenFirewall` | 도메인·개인 네트워크에서 TCP 8000 허용 (관리자 필요) |
| `-Reindex` | 자료가 안 바뀌었어도 전체 다시 색인 |
| `-NoService` | 작업 스케줄러에 등록하지 않음 (손으로 `scripts\start.ps1`) |

- 서버는 **로그온할 때** 자동으로 뜹니다(Ollama가 사용자 세션에서 돌기 때문). 서버 PC는 자동 로그온 또는 로그온 상태를 유지하고, 전원 옵션에서 절전을 끄세요.
- 오프라인 설치에는 git이 없으므로 `/health`의 `commit`은 설치 폴더의 `VERSION` 파일에서 읽습니다.

## 3. 갱신

새 묶음을 만들어 옮긴 뒤 **같은 `install.ps1`을 다시 실행**하면 됩니다. 소스는 새 버전으로 맞추고(지운 파일도 지움) 다음은 그대로 둡니다.

- `.env`, `.venv`(패키지는 묶음 wheel로 다시 맞춤), `Data\using`(색인·대화 세션·보고서·견적·브리핑 기록)
- `Data\raw\uploads`(자료실에 올린 문서), `Data\review\review.json`(검수 결과), `Data\코레일 자료`, `tools\qdrant\storage`
- 이미 있는 모델 조각은 다시 복사하지 않습니다.

`Data\raw`(업로드 제외)·`app\ingest`·`Data\synonyms.json`이 바뀌었을 때만 다시 색인합니다. 전체 색인은 업로드한 문서까지 다시 넣습니다.

**코레일 실데이터로 교체**: 저장소에서 `Data/raw/synthetic/`을 지우고 실자료를 넣어 커밋한 뒤 묶음을 다시 만들면, 설치 때 자료가 바뀐 것을 보고 재색인합니다. 실자료를 git에 넣을 수 없으면 서버의 `C:\ktx\Data\raw\uploads`에 두거나 자료실 화면으로 올리세요(소스 교체 때 지워지지 않음).

## 문제 해결

| 증상 | 확인 |
| --- | --- |
| `Ollama에 모델이 안 보입니다` | 서버에 `OLLAMA_MODELS` 환경변수가 있으면 그 폴더로 복사됨. 다른 사용자 계정으로 Ollama가 돌고 있지 않은지 확인 |
| `서버가 300초 안에 정상 상태가 되지 않았습니다` | `C:\ktx\Data\using\server.log`. 처음엔 모델을 GPU에 올리느라 느릴 수 있음 → `curl.exe http://127.0.0.1:8000/health` |
| 다른 PC에서 접속 안 됨 | `-OpenFirewall`(관리자). 네트워크 프로필이 '공용'이면 규칙이 적용되지 않음 → '개인' 또는 도메인으로 |
| 브리핑 음성이 기계음 | MeloTTS를 안 담았거나 불러오기 실패 → Windows 음성으로 대신한 것. 묶음을 `-WithTts`로 다시 만들기 |
| 음성 입력(STT) | `-Extras briefing,stt`로 묶고, 인터넷 PC의 `%USERPROFILE%\.cache\huggingface\hub\models--Systran--faster-whisper-<STT_MODEL>` 폴더를 서버 같은 위치로 복사 |
| 재순위화(`RERANK_ON=true`) | 기본 묶음에 없음 (torch가 커서). 쓰려면 `-Extras briefing,rerank` + `BAAI/bge-reranker-v2-m3` 모델 폴더를 위와 같이 복사 |

## 주의

- 묶음에는 `.env`가 들어갑니다. `GEMINI_API_KEY`·`OPENAI_API_KEY`·`TYPECAST_API_KEY`·`DATA_GO_KR_KEY`는 `pack.ps1`이 값을 비워서 담지만, 그 밖의 개발용 설정이 섞이지 않게 서버용 `.env`를 따로 만드는 것이 좋습니다.
- 인증이 없으므로 인터넷에 공개하지 않습니다(사내망 전용).
