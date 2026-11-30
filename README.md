# 코레일 현업 AX 에이전트 (내부망 설치형 MVP)

제안서 「생성형 AI 기반 건축설비 긴급 보수 및 유지관리 지원 챗봇 구축」에서 시작했습니다. 지금은 **코레일 내부망에 설치해 현업 업무를 직접 처리하는 에이전트**를 목표로 합니다.
**로컬 LLM(Ollama)** 이 사내 문서를 검색해 근거를 인용하며 답하고, 견적 검토와 보고서 작성 같은 반복 업무를 자동화합니다.
기본 구성은 외부 LLM API를 사용하지 않고 자료를 서버 안에서 처리합니다. 외부 음성 합성 서비스(Typecast)를 선택하면 낭독 문장이 외부로 전송되므로 주의가 필요합니다.

## 추진 배경

1. **처음 계획**: 코레일 매뉴얼과 업무 데이터를 받아 모델을 학습시킨 뒤 완성된 모델을 납품하려 했습니다.
2. **보안상 데이터 반출 불가**: 코레일 현업 종사자와 미팅한 결과, 보안 때문에 데이터를 외부로 반출할 수 없다는 답을 받았습니다. 밖에서 학습시켜 납품하는 방식은 할 수 없게 되었습니다.
3. **역제안**: 데이터를 가져오는 대신, **현업 업무 중 AX(AI 전환)를 할 수 있는 부분을 취합해 진행하자고 역제안**했습니다.
   - 모델은 학습시키지 않습니다.
   - 내부망 서버에 이 에이전트를 설치하고, 직원이 자료를 올리면 그 자리에서 색인해 바로 씁니다(RAG).
   - 어떤 자료를 넣어도 그 자료를 근거로 답변하고 보고서를 작성합니다.
4. **에이전트가 현업 AX에 집중하도록 개발했습니다.** 현업에서 요청한 업무와 진행 상황은 다음과 같습니다.

| 현업 업무 | 에이전트가 하는 일 | 상태 |
|---|---|---|
| **견적 검토** (표준품셈 기준) | 업체 견적서(엑셀)를 올리면 항목별로 품셈 기준 금액과 비교해 과다·과소를 판정합니다. '1식' 항목은 품셈 비율로 분해하고, 실정보고서 초안까지 만듭니다. | **개발 완료** (가상 품셈 자료로 검증, [견적 검토](#견적-검토)) |
| **보고서 작성 자동화** | 장애·사고 보고서, 사고 경위서, 점검일지, 작업계획서, 교대 인수인계서, 올린 문서의 검토보고서를 공문서 양식 Word 파일로 작성합니다. | **개발 완료** (현업 요청, 공문서 양식) |
| **안전교육 브리핑** | 작업계획서와 위험성평가 코드를 검토하고, 안전 체크포인트·교육 대본·Word 자료·음성·슬라이드 영상을 만듭니다. | **개발 완료** (실제 위험성평가표·안전보건상 위험정보를 서버에 준비해야 함, [안전교육 브리핑](#안전교육-브리핑)) |
| 매뉴얼·규정 질의응답 | 올린 문서를 검색해 근거 번호와 함께 답합니다. 근거가 없으면 "찾을 수 없음"으로 답합니다. | 개발 완료 |
| 고장 대응 지원 | 고장코드 조회, 과거 유사 사례, 안전 경고, 현장 사진·음성 질문 | 개발 완료 |
| 교육·훈련 | 상황 시나리오 훈련과 채점 | 개발 완료 |

### 사내 GPT와 다른 점

코레일 사내 GPT는 성능이 좋지 않다고 들었습니다. 이 에이전트는 범용 대화형이 아니라 **현업 업무 하나하나에 맞춘 처리 흐름**으로 만들어, 작은 로컬 모델로도 결과가 흔들리지 않게 했습니다.

- **계산은 코드가 합니다.** 견적 금액, 품셈 기준 금액, 차이율은 모두 코드로 계산합니다. LLM은 견적 항목이 어느 공종인지 애매할 때 후보 중 하나를 고르는 데만 씁니다. 그래서 숫자를 지어내지 않습니다.
- **근거 없이 답하지 않습니다.**
  - 답변마다 근거 문서 번호 `[n]`을 달고, 근거에 없으면 "찾을 수 없음"으로 답합니다.
  - 비슷한 섹션을 섞어 답하는 오류는 근거 선택 단계로 막았습니다(섹션 혼동 통과율 0.64 → 0.93).
- **보고서는 양식을 채웁니다.**
  - 사용자가 말한 사실과 근거 원문만 씁니다. 하지 않은 조치는 "확인 필요"로 남깁니다.
  - 결과는 공문서 양식(결재란, 휴먼명조 본문, '끝.' 표시)의 Word 파일로 나옵니다.
- **현업 자료로 바로 씁니다.** 자료실에서 PDF·Word·엑셀·CSV·텍스트를 올리면 그 파일만 몇 초 만에 색인에 들어갑니다.

> 지금 들어 있는 자료는 검증용입니다. `Data/raw/비상시조치.pdf`는 철도차량운전면허 표준교재이고, `Data/raw/synthetic/`(매뉴얼·고장코드·품셈·견적서·양식)는 임의로 만든 가상 자료입니다. 실제 자료는 내부망 설치 후 코레일이 직접 올립니다.

### 화면

| 화면 | 주소 | 내용 |
|---|---|---|
| 채팅 | `/` | 질문 → 근거 인용 답변. "○○ 장애 보고서 작성해줘"처럼 요청하면 Word 보고서(F01~F05). 사고 어휘 없이 "○○ 계약 조건 요약 보고서 작성해줘"처럼 요약·검토를 청하면 검토보고서(F00) |
| 견적 검토 | `/estimate` | 견적서 업로드 → 항목별 품셈 비교 표 → 실정보고서(F06) |
| 안전교육 | `/briefing` | 작업계획서 확인·수정 → 위험요인·안전조치 검토 → 체크포인트·대본·음성·슬라이드 영상 |
| 삽화 선택 | `/briefing/illust` | 안전교육 영상 카드에 쓸 코드별 삽화 후보 선택 |
| 자료실 | `/library` | 자료 올리기·지우기(올린 파일만 색인), 양식·매뉴얼 미리보기 |
| 훈련 | `/training` | 상황 시나리오 훈련 |
| 관리 | `/admin` | 질문 통계, 답변 피드백 |

## 아키텍처

```
Client ─ FastAPI ─┬─ POST /chat, /chat/stream
                  │     QueryRouter(에러코드 감지) → HybridRetriever ─┬─ Qdrant (dense, bge-m3)
                  │                                                   └─ BM25 (kiwipiepy 형태소)
                  │     → RRF 결합 → (선택) bge-reranker → 근거 선택(LLM, JSON) → 프롬프트(고른 근거+인용 규칙)
                  │     → Ollama LLM → 답변 + 인용 출처
                  │     → 보고서 요청이면 공문서 양식(.docx)에 채워 저장
                  ├─ POST /library/upload   올린 파일 하나만 청킹·임베딩해 색인에 추가 (PDF·DOCX·XLSX·CSV·TXT·MD)
                  ├─ POST /estimate/review  견적서 → 품셈 공종 매칭(LLM은 후보 선택만) → 기준 금액 계산(코드) → 실정보고서
                  ├─ POST /estimate/auto    검토 결과 → 견적 원인분석 에이전트 → F06 초안 (SSE)
                  ├─ POST /briefing/read, /briefing/review
                  │     작업계획서 → 위험성평가·사고사례 검토 → F07·음성·슬라이드 영상
                  └─ POST /ingest           Data/raw 전체 재색인
```

| 구성 | 선택 | 이유 |
|---|---|---|
| LLM | Ollama `qwen2.5:14b` (기본값), `qwen3.5:9b` (후보). `.env`에서 교체 | 한국어 성능, 16GB GPU에 임베딩 모델과 함께 올라감. 모델 비교는 아래 평가 참고 |
| 임베딩 | Ollama `bge-m3` (1024차원) | 다국어·한국어 검색 성능 |
| 벡터DB | Qdrant 1.19 (Docker) | 메타데이터 필터(기관·문서종류·에러코드), 이후 이미지 컬렉션 추가 쉬움 |
| 키워드 검색 | BM25 + kiwipiepy | 에러코드·고유 용어(PSD, CTC, 단락용 동선)는 정확히 일치해야 함 |
| 결합 | RRF(k=60), 에러코드 질의는 BM25 가중치를 높임 | 점수 스케일이 달라도 순위로 합칠 수 있음 |
| 근거 선택 | 검색 상위 5개 중 질문의 상황·기관·주체에 맞는 섹션만 LLM이 골라(최대 3개) 답변 단계에 넘김. `SELECT_ON=false`로 끔 | 비슷한 섹션(터널/승강장, 코레일/서울교통공사)을 섞어 답하는 오류 방지 |

## 사전 요구사항

| 항목 | 버전·사양 | 비고 |
|---|---|---|
| Python | 3.11 이상 | venv 또는 conda |
| Docker | Docker Desktop(Windows·macOS) / Docker Engine + Compose 플러그인(Linux) | **Qdrant만** 컨테이너로 실행 |
| [Ollama](https://ollama.com/download) | 최신 (0.40에서 검증) | 임베딩·LLM 로컬 실행. **Docker가 아니라 호스트에 직접 설치** |
| GPU | VRAM 16GB 권장 (RTX 4080 SUPER에서 검증) | `qwen2.5:14b` + `bge-m3` 동시 적재 시 약 12.1GB. CPU만 쓰면 응답이 매우 느림 |
| GPU 8GB | RTX 3070 8GB에서 검증 | `.env`에 `LLM_MODEL=qwen2.5:7b`, `EMBED_ON_CPU=true`. 14b는 41%가 CPU로 돌아 답변 45~80초 (아래 평가 참고) |
| 디스크 | 약 12GB 이상 | 모델 약 10GB + Qdrant·가상환경 등 |

- 사양이 낮은 PC·노트북(예: 맥 8GB)은 모델을 줄여야 합니다. 사양별 권장 모델과 VRAM 실측은 [`Context/models.md`](Context/models.md) 참고.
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

**`.env`를 만든 뒤 `LLM_MODEL`을 ③에서 받은 모델로 고칩니다.** `.env.example`의 기본값은 16GB GPU용 `qwen2.5:14b`입니다. Ollama·Qdrant 주소(`OLLAMA_URL`, `QDRANT_URL`)도 여기서 바꿉니다.
재순위화까지 쓰려면 `pip install -e ".[dev,stt,briefing,rerank]"`를 실행합니다(`torch` 포함, 수 GB). 안전교육 브리핑의 기본 모델 이름은 `.env`의 `BRIEFING_VLM_MODEL`, `BRIEFING_LLM_MODEL`에서 바꿀 수 있습니다. MeloTTS 음성을 쓰려면 Windows에서 별도 Python 3.10 환경을 설치합니다: `powershell -ExecutionPolicy Bypass -File scripts\setup_tts.ps1` (GPU가 없으면 `-Cpu`). 별도 설치가 없으면 Windows 내장 SAPI 음성으로 대체합니다.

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
| 응답이 수십 초 이상 걸림 | VRAM 부족으로 CPU 사용 | `ollama ps` 확인 → 더 작은 모델로 교체 ([`Context/models.md`](Context/models.md)) |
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
| GET / POST | `/library/review` | 자료·섹션별 검수 상태와 메모 조회·저장 |
| POST | `/estimate/review` | multipart `file`(xlsx·csv), `vendor`, `tolerance`(%), `title` → 항목별 비교 결과 |
| GET | `/estimate/review/{id}` | 견적 검토 결과 조회 |
| POST | `/estimate/auto` | 검토 → 원인 분석 에이전트 → F06 실정보고서 초안까지 SSE로 실행 |
| POST | `/estimate/review/{id}/agent` | 기존 검토 결과의 원인 분석 에이전트 실행 (SSE) |
| POST | `/estimate/review/{id}/report` | 실정보고서(F06) 생성 → `{id, title}`, 파일은 `GET /reports/{id}/docx` |
| GET | `/estimate/trends?vendor=` | 업체·공종별 과거 견적 경향 |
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

## 견적 검토

외부 업체 견적서(엑셀·CSV)를 선택한 표준품셈 기준 금액과 비교해 적정한지 판단하고, 실정보고서(F06) 초안을 만듭니다. 검토 화면에서 **철도·궤도** 또는 **건축** 기준을 선택할 수 있습니다.
**금액 계산은 모두 코드가 합니다.** LLM은 견적 항목명이 어느 품셈 공종인지 애매할 때 후보 중 하나를 고르는 데만 씁니다(`app/services/estimate.py`).

```
견적서 업로드 → 머리글 행 자동 탐지(품명·규격·단위·수량·단가·금액, 소계·부가세 줄 제외)
  → 품셈 공종 매칭 (과거 검토 기억 → 글자 유사도 → 애매하면 LLM이 후보 5개 중 선택)
  → 품셈 기준 금액 = Σ(품 × 노임단가) + Σ(자재 수량 × 단가) + 장비 손료 + 공구손료(노무비의 3%)
  → 차이(금액·%) · 판정(적정 / 과다 / 과소, 허용 범위 ±% 화면에서 지정)
  → 1식 항목: 품셈의 재료비·노무비·경비 비율로 분해. "L=500m"처럼 물량이 적혀 있으면 기준 금액과 비교,
              없으면 "품셈 단가로 약 ○m 분량"을 보여 주고 '물량 확인 필요'
  → 실정보고서(F06 양식, Word) 초안
```

| 기준 자료 (해마다 교체) | 파일 | 열 |
|---|---|---|
| 품셈 | `pumsem_<연도>.csv` | 코드, 공종, 규격, 단위, 구분(노무/재료/경비), 항목, 항목규격, 수량, 근거 |
| 노임단가 | `wages_<연도>.csv` | 직종, 단가, 단위, 출처 |
| 자재·장비 단가 | `materials_<연도>.csv` | 자재, 규격, 단위, 단가, 구분, 출처 |

- **철도·궤도 기준**: `Data/raw/pumsem/rail/`에 `pumsem_<연도>.csv`, `wages_<연도>.csv`, `materials_<연도>.csv`를 둡니다.
- **건축 기준**: `Data/raw/pumsem/building/`에 같은 이름의 세 CSV를 둡니다(2026 표준품셈 타일·방수·칠공사 102개 공종, `python scripts/pumsem_building_2026.py`로 다시 만듦). 노임은 대한건설협회 2026 상반기 시중노임, 재료·장비 단가는 비어 있어 기준 금액은 노무비+공구손료입니다. 두 기준은 별도로 연도를 고르고, 서로 섞이지 않습니다. 과거 철도 합성 기준(`Data/raw/synthetic/pumsem/`)은 철도 실제 기준이 없을 때만 fallback으로 사용합니다.
- `Data/raw/synthetic/pumsem/*_2026.csv`는 철도용 가상 기준(21개 공종)이고, `Data/raw/synthetic/pumsem_building/`은 건축 검토 데모용 합성 기준(36개 코드, 실제 건축 기준이 없을 때만 사용)입니다. `Data/raw/synthetic/quotes/`에는 두 분야의 예시 견적서가 있습니다.
- **건축** 기준은 재료비가 빠진 노무비 기준이라, 재료를 포함한 견적 금액과 비교하면 과다로 나오기 쉽습니다. 재료 단가는 `materials_2026.csv`에 채우면 반영됩니다.
- 검토할 때마다 항목별 업체/기준 비율을 `Data/using/estimates/history.jsonl`에 쌓습니다. 같은 업체·공종의 과거 평균(예: "이 업체 과거 3건 평균 +12%")을 함께 보여 주고, 한 번 매칭한 항목명은 다음 검토에서 같은 공종으로 잇습니다.
- 화면의 자동 검토를 사용하면 계산 결과를 바탕으로 에이전트가 단가 분해·대체 공종·업체 이력·매뉴얼을 조사하고, 확인이 필요한 항목은 업체 질문으로 정리합니다. 수치와 판정은 코드가 계산하며 원인 분석은 담당자 검토가 필요한 초안입니다.
- 확인할 것(코레일): 품셈을 엑셀로 받을 수 있는지(PDF뿐이면 표 추출이 필요), 노임·자재 단가 출처, 견적서 형식(스캔본이면 OCR 필요), 적정 허용 범위(기본 ±10%), 실정보고서 실제 양식(`F06_실정보고서.docx`를 Word로 바꾸면 됨).

## 안전교육 브리핑

작업계획서를 읽어 위험성평가 코드와 작업 내용을 확인하고, 작업 전 교육자료 초안을 만듭니다. OCR·LLM 결과는 초안이므로 **교육자료를 만들기 전에 사람이 계획서 내용을 확인·수정**해야 합니다.

```
작업계획서 업로드(PDF·사진·HWP/HWPX·TXT) 또는 직접 입력
  → 계획서 필드·위험성평가 코드 추출 (스캔본은 로컬 비전 모델 사용)
  → 사람이 OCR 결과를 확인·수정
  → 위험요인·안전조치 및 작업순서 검토, 관련 코드·보호구·공구 확인
  → 교육 체크포인트·낭독 대본·작업순서 설명 생성
  → F07 Word 브리핑 + WAV 음성 + 삽화가 포함된 MP4 슬라이드 영상 + SRT 자막
```

- **필요한 현장 자료**: 기본 경로 `Data/코레일 자료/코레일 자료/`에 `6. 위험성평가표.hwpx`와 `5. 안전보건상 위험정보.hwp`를 둡니다. 경로·파일명은 `app/config.py` 설정으로 변경할 수 있습니다. 이 내부 자료는 저장소에 포함되지 않으며, 위험성평가표가 없으면 브리핑 검토를 실행할 수 없습니다.
- **사고사례 참고**: `Data/public/sif_cases.jsonl`의 공개 중대사고 사례에서 작업과 비슷한 사례를 찾아 교육자료에 포함합니다. 사례 자료가 없으면 사례 없이 계속 진행합니다.
- **영상 삽화**: `/briefing/illust`에서 코드별 후보 삽화를 고르거나 해제할 수 있습니다. 영상은 720p 또는 1080p로 생성합니다.
- **보관**: 검토 결과와 Word 문서는 기본 1095일, 용량이 큰 음성·영상 파일은 기본 7일 보관하고 화면에서 다시 만들 수 있습니다. 기간은 환경 설정으로 조정하세요.
- **음성·개인정보**: MeloTTS는 별도 설치가 필요한 로컬 음성 엔진입니다. 선택 가능한 Typecast는 클라우드 서비스로 낭독 문장을 외부로 전송하므로, 내부·민감 정보에는 로컬 엔진을 사용하세요.

## 임시 데이터(`비상시조치.pdf`) 분석

- 92쪽, Illustrator로 만든 PDF라 텍스트 레이어가 있어 **OCR 없이 한글 추출이 잘 됨**.
- 1장 인적 오류, 2장 이례 상황(사고 조치, 열차 방호, 사상 사고, 자연재해, 테러, 단전, PSD, 열차 방호 장치).
  `2.3.4.3 운행 중 열차에서 화재 발생 시 조치`처럼 번호 제목 아래 "주체별 조치 절차"가 있는 구조라 절차형 질의응답 검증에 적합함.
- 청킹 결과: 섹션 134개, **157개 청크**(중앙값 약 360자). 섹션 경로가 목차와 정확히 일치하고, 기관 메타데이터는 한국철도공사 9, 서울교통공사 19, 공통 129.
- 한계
  - **건축설비(냉난방·환기·위생) 도메인이 아니고 에러코드가 없음**. 에러코드 경로는 코드와 테스트만 준비되어 있음.
  - `[표 2-1]` 같은 표 본문 일부는 텍스트가 아니라 벡터 그래픽이라 추출되지 않음. 그림 속 라벨은 본문에 섞여 들어감.
    그림·표가 있는 페이지는 `Data/using/figures/`에 PNG로 저장해 VLM 단계에서 캡션을 만들 때 씀.

## 평가 (`eval/qa_golden.jsonl`: 답이 있는 질문 45개 + 문서 밖 질문 5개)

검색 결과 (답이 있는 질문 45개):

| 방식 | Hit@1 | Hit@3 | Hit@5 | MRR |
|---|---|---|---|---|
| dense (bge-m3) | 0.933 | 1.000 | 1.000 | 0.967 |
| BM25 | 0.711 | 0.911 | 0.933 | 0.798 |
| **hybrid (RRF)** | **0.956** | **1.000** | **1.000** | **0.974** |

(q45 정답에 1.1.4를 추가한 뒤의 수치. 처음 측정값은 hybrid Hit@1 0.933, MRR 0.963)

생성 결과 (50문항, hybrid 검색 top-5, RTX 4080 SUPER):

| 구성 | 답변률(답이 있는 질문) | 거절률(문서 밖 질문) | 인용 정확도 | 키워드 재현율 | 중앙 지연 |
|---|---|---|---|---|---|
| **qwen2.5:14b + 근거 선택 (현재 기본값)** | 1.00 | 1.00 | **1.000** | 0.933 | 2.9초 |
| qwen2.5:14b (근거 선택 없음) | 1.00 | 1.00 | 0.978 | 0.967 | 2.7초 |
| qwen3:14b (근거 선택 없음, think off) | 1.00 | 1.00 | 0.933 | 0.967 | 3.7초 |

섹션 혼동 평가 (`eval/qa_confusion.jsonl`, `scripts/eval_confusion.py`, 14문항 × 2회): 비슷한 섹션을 섞는지 필수·금지 키워드와 인용 범위로 판정.

| 구성 | 전체 통과율 | dev (알려진 오답 4문항) | holdout (튜닝에 안 쓴 10문항) |
|---|---|---|---|
| 근거 선택 없음 | 0.643 | 0.25 | 0.80 |
| **근거 선택** | **0.929** | **1.00** | **0.90** |

- 근거 선택으로 고쳐진 사례: 터널 화재 시 "바깥까지 운전", 승강장 장시간 정차(터널 절차와 혼동), 인터록 무시 버튼 출처 오류,
  서울교통공사 PSD 고장 질문에 코레일 절차를 답하던 오류(holdout).
- 키워드 재현율 하락(0.967 → 0.933)은 답이 짧아지거나 표현이 바뀐 탓이며, 문항별로 원문과 대조해 오답이 늘지 않은 것을 확인함.
  단 "사고 나면 승무원이 제일 먼저 뭘?"에 원문 첫 항목 한 줄만 답하는 등 **답이 지나치게 짧아지는 경향**이 있음.

모델 비교 (근거 선택 포함, 2026-09-22 재평가). 모델 비교는 항상 기본 구성(근거 선택 켬)으로 한다.

| 모델 | 거절률 | 인용 정확도 | 키워드 재현율 | 혼동 통과율 | 인용 범위 정확 | 중앙 지연 (생성/혼동) | GPU (bge-m3 포함) |
|---|---|---|---|---|---|---|---|
| **qwen2.5:14b (기본값)** | 1.00 | 1.000 | 0.956 | **0.929** | 0.929 | 3.7초 / 3.5초 | 12.1GB |
| qwen3.5:9b (후보) | 0.80 | 1.000 | 0.956 | **0.929** | 1.000 | 3.2초 / 3.0초 | 10.0GB |
| ~~qwen3:14b~~ (제외) | 1.00 | 1.000 | 0.956 | 0.714 | 0.786 | 4.9초 / 4.6초 | 12.0GB |

- 답변률은 세 모델 모두 1.00, 근거 선택 JSON 실패는 모두 0회.
- `qwen3:14b`는 근거 선택과 함께 쓰면 섹션 혼동이 크게 늘어 후보에서 제외.
- `qwen3.5:9b`는 문서 밖 질문 1건(n04)에서 내용상 거절했지만 `NOT_FOUND` 문구를 바꿔 말해 `found=true`로 판정됨(관련 없는 출처가 붙음). 반복 측정으로 경향인지 확인 필요.
- `gemma4:12b`는 Ollama 0.24.0에서 받을 수 없어(더 새 버전 필요) 미평가.

**8GB GPU (RTX 3070, 2026-09-25)** — `EMBED_ON_CPU=true`, 근거 선택 포함. `인용 범위 정확`(생성)은 화면에 뜨는 출처가 **전부** 정답 섹션일 때만 통과.

| 모델 | 거절률 | 인용 정확도 | 인용 범위 정확 (생성/혼동) | 혼동 통과율 | 중앙 지연 (생성/혼동) |
|---|---|---|---|---|---|
| **qwen2.5:7b (이 사양 권장)** | 1.00 | 0.978 | 0.956 / 0.964 | **0.857** | **2.0초 / 1.6초** |
| qwen3:8b | 1.00 | 0.978 | 0.956 / 0.786 | 0.786 | 7.3초 / 6.8초 ※ |
| qwen2.5:14b | — | — | — | (16GB에서 0.929) | 45~80초 (3문항 실측, VRAM 초과) |

- ※ qwen3:8b 지연은 `localhost` 주소를 쓰던 때 측정값이다. Windows는 `localhost`를 IPv6로 먼저 시도해 Qdrant·Ollama 연결마다 약 2초를 기다렸다(기본 주소를 `127.0.0.1`로 바꾼 뒤 qwen2.5:7b가 5.0초 → 2.0초). 인용 범위 정확은 반복 실행마다 1문항 안팎으로 흔들린다.
- 남은 오답: q16 "운전 허가증을 잃어버렸어요" → 7b가 옆 섹션(휴대하지 않은 경우, 2.3.3.3)의 "정차" 절차로 답함. 정답(2.3.3.4)은 "그대로 운전". 16GB GPU에서 14b로 돌리면 섹션 혼동이 더 적다.
- 남은 실패: "강풍이 불 때 기관사 운전" → 정답 2.6.3.1(폭풍우 발생 시 조치 요령)이 **검색 상위 10개에 없음**("강풍" ↔ "폭풍우·풍속" 어휘 차이). 검색 쪽 과제.

세부 결과는 `eval/results/`에 저장됩니다.

⚠️ 평가 질문은 개발자가 문서를 보고 구어체로 바꿔 쓴 것이라 **실제 현장 질의보다 쉬울 수 있습니다**.
코레일 데이터를 받으면 현장 직원이 실제로 한 질문으로 평가셋을 다시 만드는 것을 권장합니다.

## 프로젝트 구조

```
app/
  config.py  schemas.py  deps.py(서비스 조립)  main.py(API·화면)
  ingest/      loader.py(PDF·DOCX·TXT) cleaner.py chunker.py pipeline.py(전체·파일 하나 색인) error_codes.py(표 로더)
  retrieval/   embedder.py vector_store.py bm25.py hybrid.py(RRF) reranker.py router.py synonyms.py
  generation/  prompts.py llm.py selector.py(근거 선택) chat.py(세션·인용·7b 보정) report.py(양식 채우기)
  agent/       estimate_agent.py (견적 원인분석 도구 에이전트)
  briefing/    작업계획서 읽기·위험성평가 검토·사고사례·삽화·Word·음성·영상 생성
  services/    estimate.py(견적 검토) library.py(자료실) training.py media.py(사진·음성) safety.py logs.py
  static/      채팅·견적 검토·안전교육·삽화·자료실·훈련·관리 화면 (빌드 도구·외부 CDN 없음)
  templates/   report_template.docx (기본 보고서 양식)
scripts/  ingest.py ask.py eval.py eval_confusion.py eval_briefing.py make_forms.py(F01~F07 양식 생성)
          pumsem_building_2026.py pumsem_rail_2026.py setup_tts.ps1 start.ps1
eval/     qa_golden.jsonl  qa_confusion.jsonl  qa_synthetic.jsonl  results/
tests/    pytest (외부 서비스 없이 실행)
```

## 알려진 이슈 · 할 일

코레일 데이터를 받기 전에 처리할 수 있는 것부터 적었습니다. 근거와 수치는 `Context/MVP_performance.md`에 있습니다.

### 검색·생성

- [x] **어휘가 다르면 검색이 안 됨**: "강풍이 불 때 기관사 운전"의 정답 2.6.3.1(폭풍우 발생 시 조치 요령)이 검색 상위 10개 안에 없었습니다.
  → `Data/synonyms.json` 동의어 사전으로 BM25 질의를 확장합니다(`app/retrieval/synonyms.py`, 재색인 불필요). h06 정답 순위가 hybrid 4위에서 1위로 올랐고, BM25 Hit@1은 0.711에서 0.733으로 올랐으며, hybrid는 기준선과 같습니다(0.956).
  사전에는 **매뉴얼에 없는 사용자 표현만** 넣습니다. 정전→단전(매뉴얼에 이미 있음)을 넣었더니 hybrid Hit@1이 떨어졌고, 불→화재(dense가 이미 잇는 말)를 넣었더니 비슷한 화재 섹션이 섞여 h07 답변이 틀렸습니다.
- [ ] **답이 너무 짧아짐**: 근거 선택을 켠 뒤 "사고 나면 승무원이 제일 먼저 뭘?"에 원문 첫 항목 한 줄만 답합니다. 틀린 답은 아니지만 현장에서는 전체 절차를 같이 주는 편이 낫습니다.
  → 프롬프트를 조정하고, 키워드 재현율(0.967 → 0.933)이 회복되는지 확인합니다.
- [ ] **재순위화 미측정**: `reranker.py`는 있지만 성능을 재지 않았습니다.
  → `pip install -e ".[dev,rerank]"` 후 `python scripts/eval.py --rerank --generate`로 Hit@1과 섹션 혼동 통과율이 오르는지 봅니다.

### 평가

- [ ] **자동 지표가 느슨함**: 인용 정확도는 근거 여러 개 중 하나만 맞아도 정답으로 칩니다. 지금까지는 감점된 문항만 원문과 대조했으므로, 감점되지 않은 문항에도 오류가 숨어 있을 수 있습니다.
  → 45문항 전체 답변을 사람이 원문과 대조해 상황·주체·출처가 맞는지 채점합니다.
- [ ] **q25 정답 범위**: `eval/qa_golden.jsonl`의 q25 정답이 서울교통공사(2.4.4.10) 하나뿐입니다. 한국철도공사 섹션(2.4.2.1)도 정답에 넣을지 검토해야 합니다.
- [ ] **다중 턴 평가 없음**: 후속 질문은 수동으로 3건(기관 전환, 장소 전환, "그 다음엔?")과 주제 전환 1건만 확인했습니다. → 세션 단위 평가셋을 추가합니다.
- [ ] **평가셋이 작음**: 50문항, 섹션 혼동 14문항이고 개발자가 직접 쓴 질문입니다. → 코레일 데이터를 받으면 현장 직원이 실제로 한 질문으로 다시 만듭니다.

### 데이터·기능

- [ ] **표 본문 추출 안 됨**: `[표 2-1]` 등 일부 표는 벡터 그래픽이라 텍스트가 없습니다. → VLM/OCR 단계에서 처리합니다.
- [ ] **스캔본·HWP 견적서 미지원**: 지금은 엑셀·CSV 견적서만 읽습니다. 현업 견적서가 스캔 PDF나 HWP라면 OCR·변환이 필요합니다.

## 다음 단계

1. **코레일에 확인할 것 (견적 검토)**
   - 표준품셈을 엑셀로 받을 수 있는지
   - 노임·자재 단가 출처
   - 견적서 형식
   - 적정 허용 범위(기본 ±10%)
   - 실정보고서 실제 양식
2. **내부망 설치**: 서버 PC에 설치(`scripts/start.ps1`)한 뒤, 현업이 실제 매뉴얼·품셈·양식을 자료실에 올립니다. 실제 질문으로 평가셋을 다시 만듭니다.
3. **보고서 양식 교체**: `Data/raw/synthetic/forms/`의 가상 양식을 코레일 실제 양식(Word)으로 바꿉니다. 자리표시자 `{{제목}} {{보고일시}} {{본문}}`만 지키면 됩니다.
4. **현업 AX 업무 추가 발굴**: 견적 검토·보고서 다음으로 자동화할 반복 업무를 현업과 함께 정합니다.
5. **사내망 HTTPS**: 브라우저 마이크(음성 질문)는 HTTPS에서만 동작합니다.
