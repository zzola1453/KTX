# 설치 · 실행 · API

[README로 돌아가기](../README.md)

## 사전 요구사항

| 항목 | 버전·사양 | 비고 |
|---|---|---|
| Python | 3.11 이상 | venv 또는 conda |
| Docker | Docker Desktop(Windows·macOS) / Docker Engine + Compose 플러그인(Linux) | **Qdrant만** 컨테이너로 실행 |
| [Ollama](https://ollama.com/download) | 최신 (0.40에서 검증) | 임베딩·LLM 로컬 실행. **Docker가 아니라 호스트에 직접 설치** |
| GPU | VRAM 16GB 권장 (RTX 4080 SUPER에서 검증) | `qwen2.5:14b` + `bge-m3` 동시 적재 시 약 12.1GB. CPU만 쓰면 응답이 매우 느림 |
| GPU 8GB | RTX 3070 8GB에서 검증 | `.env`에 `LLM_MODEL=qwen2.5:7b`, `EMBED_ON_CPU=true`. 14b는 41%가 CPU로 돌아 답변 45~80초 (아래 평가 참고) |
| 디스크 | 약 12GB 이상 | 모델 약 10GB + Qdrant·가상환경 등 |

- 사양이 낮은 PC·노트북(예: 맥 8GB)은 모델을 줄여야 합니다. 사양별 권장 모델과 VRAM 실측은 [`Context/models.md`](../Context/models.md) 참고.
- `pytest`는 위 외부 서비스 없이도 돌아갑니다.

## 설치

전체 순서는 OS와 관계없이 같습니다: **① Docker·Ollama 설치 → ② 코드 받기·Qdrant 실행 → ③ 모델 받기 → ④ 파이썬 환경 → ⑤ 색인 → ⑥ 실행**.
①만 OS별로 다르고 ②부터는 명령이 거의 같습니다(가상환경 활성화·파일 복사 명령만 다름).

### ① OS별 준비 (Docker·Ollama)

<details open>
<summary><b>Windows</b></summary>

1. [Docker Desktop](https://www.docker.com/products/docker-desktop/) 설치 후 실행 (WSL2 백엔드 권장)
2. [Ollama](https://ollama.com/download) Windows 설치 파일 실행. 설치 후 백그라운드에서 `localhost:11434`로 동작
   - WSL 안에 Linux용 Ollama를 설치해도 됩니다(개발 PC는 이 방식). WSL의 `localhost:11434`는 Windows에서도 그대로 접속됩니다.
3. NVIDIA 드라이버가 최신인지 확인: `nvidia-smi`

</details>

<details>
<summary><b>macOS (Apple Silicon)</b></summary>

1. [Docker Desktop for Mac](https://www.docker.com/products/docker-desktop/) 설치 후 실행 (메뉴바에 고래 아이콘이 떠 있어야 함)
2. Ollama를 **맥 앱으로 직접 설치**: [ollama.com/download](https://ollama.com/download) 또는
   ```bash
   curl -fsSL https://ollama.com/install.sh | sh
   ```
   > ⚠️ Ollama를 Docker 컨테이너로 띄우지 마세요. Docker Desktop for Mac 안에서는 GPU(Metal)를 쓸 수 없어 CPU로만 돌고 매우 느립니다.
3. 메모리 확인: 사과 메뉴 → 이 Mac에 관하여. 통합 메모리 중 GPU가 쓸 수 있는 양은 약 2/3~3/4입니다.

   | 통합 메모리 | 권장 LLM (`.env`의 `LLM_MODEL`) |
   |---|---|
   | 24GB 이상 | `qwen2.5:14b` (기본값 그대로) |
   | 16GB | `qwen3.5:9b` 또는 `qwen2.5:7b` |
   | 8GB | `qwen2.5:3b` + `LLM_NUM_CTX=4096`. 품질 저하가 크므로 가능하면 GPU PC를 서버로 쓰고 브라우저로 접속 |

- Intel 맥은 GPU 가속이 사실상 안 되므로 권장하지 않습니다.

</details>

<details>
<summary><b>Linux (Ubuntu 기준)</b></summary>

1. NVIDIA 드라이버 설치 확인: `nvidia-smi`가 GPU를 보여야 합니다.
2. Docker Engine + Compose 플러그인 설치 ([공식 문서](https://docs.docker.com/engine/install/ubuntu/))
   ```bash
   curl -fsSL https://get.docker.com -o get-docker.sh
   sudo sh get-docker.sh                     # docker-ce, docker-compose-plugin 포함

   # sudo 없이 docker 쓰기 (적용하려면 로그아웃 후 재로그인 또는 newgrp docker)
   sudo usermod -aG docker $USER
   newgrp docker
   docker run hello-world                    # 동작 확인
   ```
3. Ollama 설치 (systemd 서비스로 등록되어 부팅 시 자동 실행)
   ```bash
   curl -fsSL https://ollama.com/install.sh | sh
   systemctl status ollama                   # active (running) 확인
   ```

</details>

### ② 코드 받기 · Docker로 Qdrant 실행

```bash
git clone https://github.com/zzola1453/KTX.git
cd KTX
```

Docker는 벡터DB **Qdrant 하나만** 띄웁니다(`docker-compose.yml`). 이미지 `qdrant/qdrant:v1.19.0`, 포트 6333(REST)·6334(gRPC), 데이터는 Docker 볼륨 `ktx_qdrant_data`에 저장됩니다.

```bash
# docker-compose.yml 이 있는 프로젝트 폴더(KTX)에서 실행
docker compose up -d                       # 백그라운드 실행 (restart: unless-stopped 라 재부팅 후에도 자동 시작)
docker compose ps                          # ktx-qdrant 가 running 인지 확인
curl localhost:6333/collections            # JSON 응답이 오면 정상
```

| 작업 | 명령 | 비고 |
|---|---|---|
| 상태 확인 | `docker compose ps` | |
| 로그 보기 | `docker compose logs -f qdrant` | |
| 중지 | `docker compose stop` | 데이터 유지 |
| 컨테이너 삭제 | `docker compose down` | 데이터(볼륨)는 유지 |
| **데이터까지 삭제** | `docker compose down -v` | 색인이 사라지므로 `python scripts/ingest.py` 다시 실행 |
| 웹 대시보드 | http://localhost:6333/dashboard | 컬렉션·포인트 수 확인 |

### ③ 모델 받기

GPU VRAM에 맞춰 **한 줄을 골라** 받고, 같은 모델 이름을 `.env`의 `LLM_MODEL`에 적습니다(④에서 `.env`를 만든 뒤).
`.env`의 모델과 받은 모델이 다르면 채팅 화면 왼쪽 아래에 **"모델 미설치: qwen2.5:14b"** 처럼 뜨고 답변이 안 나옵니다.

| GPU VRAM (`nvidia-smi`로 확인) | 받을 모델 | `.env` |
|---|---|---|
| 16GB 이상 | `ollama pull bge-m3`<br>`ollama pull qwen2.5:14b` (9.0GB) | `LLM_MODEL=qwen2.5:14b` (기본값 그대로) |
| 8~12GB | `ollama pull bge-m3`<br>`ollama pull qwen2.5:7b` (4.7GB) | `LLM_MODEL=qwen2.5:7b`<br>`EMBED_ON_CPU=true` |
| GPU 없음·저사양 | GPU PC를 서버로 쓰고 브라우저로 접속 (아래 ⑥) | |

선택 기능용 모델:

| 기능 | 설치 | 없으면 |
|---|---|---|
| 현장 사진 분석 | `ollama pull qwen2.5vl:7b` (6GB) | 사진은 무시하고 글로만 검색 (안내 문구 표시) |
| 안전교육 작업계획서 읽기·검토 | `ollama pull qwen3.5:9b` | 모델이 없으면 브리핑 읽기·검토 불가 |
| 서버 음성 인식 | `pip install -e ".[stt]"` → 첫 사용 때 whisper small(약 0.5GB) 자동 다운로드 | 브라우저 음성 인식으로 대체 (인터넷 필요) |

Windows에서 Ollama를 WSL에 설치했다면 이 명령은 WSL 터미널에서 실행합니다.

### ④ 파이썬 환경

| | Windows (PowerShell) | macOS / Linux |
|---|---|---|
| 가상환경 생성 | `python -m venv .venv` | `python3 -m venv .venv` |
| 활성화 | `.venv\Scripts\activate` | `source .venv/bin/activate` |
| 설정 파일 | `copy .env.example .env` | `cp .env.example .env` |

conda를 쓴다면 venv 대신 `conda create -n ktx python=3.11 && conda activate ktx`.

```bash
pip install -e ".[dev,stt,briefing]"       # stt: 서버 음성 인식, briefing: 브리핑 영상·이미지 생성
```

재순위화까지 쓰려면 `pip install -e ".[dev,stt,briefing,rerank]"`를 실행합니다(`torch` 포함, 수 GB). 안전교육 브리핑의 기본 모델 이름은 `.env`의 `BRIEFING_VLM_MODEL`, `BRIEFING_LLM_MODEL`에서 바꿀 수 있습니다. MeloTTS 음성을 쓰려면 Windows에서 별도 Python 3.10 환경을 설치합니다: `powershell -ExecutionPolicy Bypass -File scripts\setup_tts.ps1` (GPU가 없으면 `-Cpu`). 별도 설치가 없으면 Windows 내장 SAPI 음성으로 대체합니다.

**`.env`를 만든 뒤 `LLM_MODEL`을 ③에서 받은 모델로 고칩니다.** `.env.example`의 기본값은 16GB GPU용 `qwen2.5:14b`입니다. Ollama·Qdrant 주소(`OLLAMA_URL`, `QDRANT_URL`)도 여기서 바꿉니다.

### ⑤ 색인 · ⑥ 실행

```bash
python scripts/ingest.py                   # Data/raw/*.pdf 색인. --dry-run: 청킹만 (Data/using/chunks.jsonl 검수용)
uvicorn app.main:app --port 8000           # 문서: http://localhost:8000/docs
python scripts/ask.py                      # 또는 터미널 대화 모드 (빈 줄/exit로 종료)
```

- 색인할 매뉴얼 PDF는 `Data/raw/`에 둡니다. 색인 결과(`Data/using/`)는 git에 올리지 않으므로 **clone 후 반드시 `ingest.py`를 한 번 실행**해야 합니다.
- Windows 서버 PC에서는 `powershell -ExecutionPolicy Bypass -File scripts\start.ps1` 하나로 Qdrant(Docker 또는 `%LOCALAPPDATA%\qdrant\qdrant.exe`)와 서버를 사내망용으로 띄웁니다. `/ingest`(재색인)는 서버 PC에서만 호출할 수 있습니다.
- 다른 PC(예: 저사양 노트북)에서 쓰려면 GPU PC에서 `uvicorn app.main:app --host 0.0.0.0 --port 8000`으로 띄우고 `http://<GPU PC IP>:8000/docs`로 접속합니다. 방화벽에서 8000 포트를 열어야 하며, 인증이 없으므로 신뢰할 수 있는 네트워크에서만 쓰세요.

### 설치 확인

서버를 띄운 뒤 `curl localhost:8000/health`:

```json
{"llm_model": "qwen2.5:14b", "embed_model": "bge-m3", "indexed_chunks": 157, "qdrant": "ok",
 "ollama": "ok", "models_ready": {"qwen2.5:14b": true, "bge-m3": true}}
```

첫 질문 후 `ollama ps`의 `PROCESSOR`가 `100% GPU`면 GPU를 제대로 쓰는 것입니다. `CPU/GPU`로 나뉘어 있으면 VRAM이 부족한 상태라 응답이 크게 느려집니다.

### 문제 해결

| 증상 | 원인 | 해결 |
|---|---|---|
| `ingest.py`에서 `Connection refused` (`[Errno 61]` macOS / `[Errno 111]` Linux / `WinError 10061` Windows), 스택에 `qdrant_client` | Qdrant가 안 떠 있음 | Docker Desktop 실행 확인 → 프로젝트 폴더에서 `docker compose up -d` |
| `Cannot connect to the Docker daemon` | Docker Desktop 미실행 / Linux에서 서비스 중지 | 앱 실행 / `sudo systemctl start docker` |
| `permission denied ... docker.sock` (Linux) | docker 그룹 미적용 | `sudo usermod -aG docker $USER` 후 재로그인 |
| `no configuration file provided` | 프로젝트 폴더 밖에서 compose 실행 | `docker-compose.yml`이 있는 폴더로 이동 |
| 스택에 `ollama`와 `Connection refused` | Ollama 미실행 | macOS: 앱 실행 / Linux: `systemctl start ollama` / Windows: 트레이 아이콘 확인 |
| 채팅 화면에 `모델 미설치: …` | `.env`의 `LLM_MODEL`/`EMBED_MODEL`을 Ollama에 안 받음 | `ollama list`로 확인 → 그 이름으로 `ollama pull` 하거나 `.env`를 받은 모델로 고친 뒤 서버 재시작 |
| `model "..." not found` | 모델 미설치 | `ollama pull <모델명>` (`.env`의 `LLM_MODEL`과 이름이 같아야 함) |
| `pull model manifest: 412 ... requires a newer version of Ollama` | Ollama 버전이 낮음 | Ollama 재설치(위 설치 명령)로 업데이트 |
| 응답이 수십 초 이상 걸림 | VRAM 부족으로 CPU 사용 | `ollama ps` 확인 → 더 작은 모델로 교체 ([`Context/models.md`](../Context/models.md)) |
| 포트 6333 또는 8000 충돌 | 다른 프로그램이 사용 중 | 해당 프로그램 종료 또는 포트 변경 후 `.env`의 주소도 수정 |

### CLI

```bash
python scripts/ask.py                                  # 대화 모드 (후속 질문 가능, 빈 줄/exit로 종료)
python scripts/ask.py "운행 중 열차에서 화재가 발생하면 차장은 어떻게 조치하나요?"   # 한 번만 질문
python scripts/ask.py --retrieve-only --mode bm25 "PSD 인터록 무시"
python scripts/eval.py [--generate] [--rerank] [--model qwen2.5:14b] [--no-select]
python scripts/eval_confusion.py [--repeat 2] [--model qwen2.5:14b] [--no-select]
pytest
```

`--no-select`는 근거 선택 단계의 효과를 재는 용도로만 씁니다. 모델 비교는 항상 근거 선택을 켠 기본 구성으로 합니다.

## API

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/health` | Qdrant·Ollama 상태, 색인된 청크 수, 모델 준비 여부 |
| POST | `/ingest` | `Data/raw` 전체를 다시 색인 |
| POST | `/chat` | `{question, session_id?, top_k?, org?}` → `{answer, found, sources[], session_id, route, model}` |
| POST | `/chat/stream` | SSE: `meta` → `token`(여러 번) → `sources` |
| GET | `/reports/{id}/docx` · `/reports/{id}/md` | 작성된 보고서 내려받기 (7일 보관) |
| POST | `/handover` | 근무 중 질문·답변 → 교대 인수인계서(F05) |
| GET | `/library/tree` | 자료실 목록 (매뉴얼·양식·표·올린 자료) |
| POST / DELETE | `/library/upload` | 자료 올리기(multipart `file`, 그 파일만 색인) / 올린 자료 지우기(`?path=uploads/…`) |
| POST | `/estimate/review` | multipart `file`(xlsx·csv), `vendor`, `tolerance`(%), `title` → 항목별 비교 결과 |
| POST | `/estimate/review/{id}/report` | 실정보고서(F06) 생성 → `{id, title}`, 파일은 `GET /reports/{id}/docx` |
| GET | `/estimate/review/{id}` | 견적 검토 결과 조회 |
| POST | `/estimate/auto` | 검토 → 원인 분석 에이전트 → F06 실정보고서 초안까지 SSE로 실행 |
| POST | `/estimate/review/{id}/agent` | 기존 검토 결과의 원인 분석 에이전트 실행 (SSE) |
| GET | `/estimate/trends?vendor=` | 업체·공종별 과거 견적 경향 |
| GET / POST | `/library/review` | 자료·섹션별 검수 상태와 메모 조회·저장 |
| POST | `/briefing/read` | 작업계획서(PDF·사진·HWP/HWPX·TXT) 읽기 초안 |
| POST | `/briefing/review` | 수정한 계획서 검토, 체크포인트·교육자료·미디어 생성 |
| GET | `/briefing/history`, `/briefing/{id}/result`, `/briefing/{id}/status` | 교육 기록·검토 결과·미디어 생성 상태 |
| GET / POST | `/briefing/{id}/{docx,wav,mp4,srt}`, `/briefing/{id}/media`, `/briefing/{id}/card/{n}` | 브리핑 파일 내려받기, 음성·영상 재생성, 카드 이미지 조회 |
| GET / POST | `/briefing/codes`, `/briefing/illust/list`, `/briefing/illust/choose` | 위험성평가 코드·삽화 후보 조회 및 영상 삽화 선택 |
| GET / POST | `/glossary`, `/training/scenarios`, `/training/grade`, `/feedback`, `/admin/stats`, `/stt` | 용어집, 훈련, 피드백, 관리 통계, 서버 음성 인식 |

- `sources`에는 답변에서 `[n]`으로 **실제로 인용된** 근거만 들어갑니다(섹션 번호, 경로, 인쇄 쪽번호, 기관).
- 근거가 없으면 `found=false`, `sources=[]`이고, 답변은 "제공된 매뉴얼에서 해당 내용을 찾을 수 없습니다."로 시작합니다.
- `session_id`를 넘기면 최근 4턴의 대화를 이어갑니다(sqlite `Data/using/sessions.db`, 서버를 재시작해도 남음). 후속 질문("그럼 서울교통공사는?")은 직전 질문과 합쳐서 검색합니다.
- `org`로 기관 필터를 겁니다(`한국철도공사` / `서울교통공사` / `공통`).
