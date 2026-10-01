# 설비 긴급 보수·유지관리 지원 챗봇 (MVP)

제안서 「생성형 AI 기반 건축설비 긴급 보수 및 유지관리 지원 챗봇 구축」의 MVP입니다.
질문이나 에러코드를 받으면 사내 매뉴얼을 검색(RAG)하고, **로컬 LLM(Ollama)** 이 근거를 인용해 조치 절차를 답합니다.
외부 LLM API는 쓰지 않습니다.

> 코레일 데이터를 받기 전까지 `Data/raw/비상시조치.pdf`(철도차량운전면허 표준교재, 기관사용)로 파이프라인을 검증합니다.
> 도메인에 종속되지 않게 만들었으므로 코레일 데이터가 오면 `Data/raw`만 교체하고 다시 색인하면 됩니다.

## 아키텍처

```
Client ─ FastAPI ─┬─ POST /chat, /chat/stream
                  │     QueryRouter(에러코드 감지) → HybridRetriever ─┬─ Qdrant (dense, bge-m3)
                  │                                                   └─ BM25 (kiwipiepy 형태소)
                  │     → RRF 결합 → (선택) bge-reranker → 근거 선택(LLM, JSON) → 프롬프트(고른 근거+인용 규칙)
                  │     → Ollama LLM → 답변 + 인용 출처
                  └─ POST /ingest
                        PDF(PyMuPDF) → 머리글/쪽번호 제거·줄바꿈 복원 → 번호 제목 기준 섹션 청킹 → 임베딩 → Qdrant + BM25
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
| [Ollama](https://ollama.com/download) | 최신 (0.24.0에서 검증) | 임베딩·LLM 로컬 실행. **Docker가 아니라 호스트에 직접 설치** |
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

```bash
ollama pull bge-m3                         # 임베딩 (1.2GB, 필수)
ollama pull qwen2.5:14b                    # LLM (9.0GB). 저사양이면 위 macOS 표 참고해 다른 모델을 받고 .env 수정
```

Windows에서 Ollama를 WSL에 설치했다면 이 명령은 WSL 터미널에서 실행합니다.

### ④ 파이썬 환경

| | Windows (PowerShell) | macOS / Linux |
|---|---|---|
| 가상환경 생성 | `python -m venv .venv` | `python3 -m venv .venv` |
| 활성화 | `.venv\Scripts\activate` | `source .venv/bin/activate` |
| 설정 파일 | `copy .env.example .env` | `cp .env.example .env` |

conda를 쓴다면 venv 대신 `conda create -n ktx python=3.11 && conda activate ktx`.

```bash
pip install -e ".[dev]"                    # 재순위화까지 쓰려면 ".[dev,rerank]" (torch 포함, 수 GB)
```

`.env`에서 모델명(`LLM_MODEL`), Ollama·Qdrant 주소(`OLLAMA_URL`, `QDRANT_URL`) 등을 바꿀 수 있습니다.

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

- `sources`에는 답변에서 `[n]`으로 **실제로 인용된** 근거만 들어갑니다(섹션 번호, 경로, 인쇄 쪽번호, 기관).
- 근거가 없으면 `found=false`, `sources=[]`이고, 답변은 "제공된 매뉴얼에서 해당 내용을 찾을 수 없습니다."로 시작합니다.
- `session_id`를 넘기면 최근 4턴의 대화를 이어갑니다(인메모리라 서버를 재시작하면 사라짐). 후속 질문("그럼 서울교통공사는?")은 직전 질문과 합쳐서 검색합니다.
- `org`로 기관 필터를 겁니다(`한국철도공사` / `서울교통공사` / `공통`).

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
- `gemma4:12b`는 Ollama 0.24.0에서 받을 수 없어(더 새 버전 필요) 미평가. → 0.34.4로 올린 뒤의 결과는 아래 [모델 성능 실험](#모델-성능-실험-벤치마크) 참고.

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

## 모델 성능 실험 (벤치마크)

**목적**: 어떤 로컬 LLM을 쓰는 것이 **가성비**가 가장 좋은지 고른다.
여기서 가성비는 "답변 품질이 기준 이상인 모델 중에서 **GPU 메모리를 덜 쓰고 더 빨리 답하는** 모델"이라는 뜻이다.
품질이 같다면 메모리를 적게 쓰는 모델일수록 더 싼 GPU에서도 돌릴 수 있고, 빠를수록 현장에서 기다리는 시간이 줄어든다.

- 측정일: 2026-09-24 ~ 25
- 환경: RTX 4080 SUPER 16GB, **Ollama 0.34.4** (0.24.0에서 업데이트), WSL
- 조건: 모든 모델을 실제 운영과 같은 구성(하이브리드 검색 + **근거 선택 켬**, temperature 0.1, num_ctx 8192)으로 측정
- 문항: 기본 평가 50문항(`qa_golden.jsonl`) + 섹션 혼동 평가 14문항 × 2회(`qa_confusion.jsonl`)

### 실행 방법

```bash
# 모델 여러 개를 순서대로 측정 (모델당 약 8분)
python scripts/bench_models.py --models qwen3.5:9b,gemma4:12b,qwen2.5:14b

# 중간에 멈췄으면 이미 끝난 모델은 건너뛰고 이어서 실행
python scripts/bench_models.py --models ... --skip-existing
```

- 모델마다 다른 모델을 메모리에서 내린 뒤 → 새로 올리는 시간 측정 → 워밍업 1회 → 50문항 평가 → GPU 메모리 측정 → 섹션 혼동 평가 순으로 진행한다.
- 결과: 모델별 상세 `eval/results/bench/<모델>.json`, 전체 비교표 `eval/results/bench_<날짜>.md`
- 새 모델이 thinking(추론 과정 출력) 모델이면 `app/generation/llm.py`의 `think=False` 대상 목록에 이름을 추가해야 한다.

### 용어 설명

| 용어 | 뜻 | 좋은 방향 |
|---|---|---|
| **섹션 혼동 통과율** | 비슷한 내용의 다른 섹션(예: 터널 안 화재 ↔ 승강장 화재, 한국철도공사 ↔ 서울교통공사 절차)을 섞지 않고 **정확한 섹션 내용으로만** 답한 비율. 반드시 들어가야 할 핵심 표현이 있고, 들어가면 안 될 다른 섹션 표현이 없고, 인용한 출처가 모두 정답 섹션이어야 통과 | 높을수록 |
| **holdout** | 섹션 혼동 문항 중 프롬프트를 고칠 때 **참고하지 않은** 10문항. 이 점수가 높아야 "평가셋에 맞춰 튜닝한 덕"이 아니라 실제 실력이라고 볼 수 있음 | 높을수록 |
| **인용 정확도** | 답변 속 `[1]` 같은 출처 표시가 실제 정답 섹션을 가리키는 비율 | 높을수록 |
| **거절률** | 매뉴얼에 없는 질문(예: "에어컨 CH05 에러")에 지어내지 않고 "찾을 수 없습니다"라고 답한 비율. 정해진 문구로 시작해야 거절로 인정(화면·API가 이 문구로 판정하기 때문) | 1.0이어야 함 |
| **답변률** | 매뉴얼에 답이 있는 질문에 "찾을 수 없음"이라고 하지 않고 실제로 답한 비율 | 높을수록 |
| **키워드 재현율** | 정답에 꼭 들어가야 할 핵심 단어가 답변에 들어간 비율. 표현만 달라도 깎이므로 참고용 | 높을수록 |
| **근거 선택 실패** | 답하기 전에 LLM이 검색 결과 중 맞는 근거를 고르는 단계(JSON 형식으로 출력)에서 형식을 못 지킨 비율. 실패해도 에러는 안 나지만 섹션 혼동 방지 효과가 사라짐 | 0에 가까울수록 |
| **VRAM** | 모델이 차지하는 GPU 메모리(GB). 임베딩 모델 bge-m3(약 1.1GB)는 제외한 LLM만의 크기. 이 값이 GPU 용량보다 크면 일부가 CPU로 넘어가 크게 느려짐 | 낮을수록 |
| **지연 (중앙값)** | 질문 하나에 답이 끝날 때까지 걸린 시간(검색 + 근거 선택 + 답변 생성)을 줄 세웠을 때 **가운데 값**. 평균보다 튀는 값에 덜 흔들림 | 짧을수록 |
| **지연 (p90)** | 질문 10개 중 9개는 이 시간 안에 끝난다는 뜻. "느릴 때는 얼마나 느린가"를 보는 값 | 짧을수록 |
| **생성 속도 (tok/s)** | 1초에 만들어 내는 토큰(글자 조각) 수. 한국어는 대략 1토큰 ≈ 1~2글자 | 높을수록 |
| **품질 게이트** | 가성비를 따지기 전에 넘어야 하는 최소 품질 기준. 이번 실험: 혼동 통과율 ≥ 0.857(기준 모델 대비 2문항 이내 손실), 인용 정확도 ≥ 0.93, 거절률 = 1.0, 근거 선택 실패 ≤ 5%, GPU에 전부 적재 | — |
| **파레토** | 게이트를 통과한 모델 중 "메모리도 더 크고 속도도 더 느린" 모델이 따로 있는 경우를 빼고 남은 모델들. 즉 둘 다 밀리는 모델은 고를 이유가 없다는 뜻 | — |
| **dev** | 섹션 혼동 문항 중 이전에 틀렸던 것을 고치려고 **참고한** 4문항 (holdout의 반대) | 높을수록 |

### 1차: 후보 8개 비교 (각 1회)

16GB GPU에 임베딩 모델과 함께 올라가는 모델을 크기별로 골랐다. VRAM이 작은 순서.

| 모델 | 혼동 통과율 | 인용 정확도 | 거절률 | 답변률 | 키워드 | VRAM | 지연 중앙 / p90 | 생성 속도 | 판정 |
|---|---|---|---|---|---|---|---|---|---|
| `qwen3.5:2b` | 0.393 | 1.000 | 0.4 | 0.733 | 0.879 | 2.3GB | 1.0 / 1.9초 | 185 tok/s | ❌ 혼동·거절 |
| `gemma3:4b` | 0.643 | 0.867 | 0.8 | 1.000 | 0.922 | 2.8GB | 1.6 / 2.3초 | 162 tok/s | ❌ 혼동·인용·거절 |
| `qwen3.5:4b` | 0.929 | 1.000 | 0.4 | 0.956 | 0.953 | 3.1GB | 1.6 / 2.7초 | 142 tok/s | ❌ 거절 문구 |
| **`qwen3.5:9b`** | 0.857 | 1.000 | 1.0 | 0.978 | 0.932 | **5.3GB** | **1.8 / 3.1초** | 97 tok/s | ✅ 파레토 |
| `exaone3.5:7.8b` | 0.571 | 0.978 | 0.8 | 1.000 | 0.922 | 5.5GB | 2.0 / 2.8초 | 118 tok/s | ❌ 혼동·거절 |
| `llama3.1:8b` | 0.714 | 1.000 | 1.0 | 0.978 | 0.841 | 5.5GB | 1.5 / 2.5초 | 117 tok/s | ❌ 혼동 |
| `gemma4:12b` | 0.929 | 0.978 | 1.0 | 1.000 | 1.000 | 7.8GB | 5.5 / 8.7초 | 70 tok/s | ✅ |
| `qwen2.5:14b` (현재 기본값) | 0.857 | 1.000 | 1.0 | 1.000 | 0.967 | 9.7GB | 2.8 / 5.5초 | 67 tok/s | ✅ |

- `qwen3.5:4b`: 섹션 혼동은 0.929로 좋지만, 문서 밖 질문 5개 중 3개에서 거절은 하면서도 **정해진 거절 문구로 시작하지 않아** 답변으로 처리됨. 프롬프트 지시문을 답변에 그대로 따라 쓰는 경향도 있음. 거절 문구 처리를 보완하면 저사양 GPU(4GB급) 후보가 될 수 있음.
- `exaone3.5:7.8b`: 한국어 특화 모델이지만 섹션 혼동이 많음. 또 **비상업 라이선스**라 실제 배포하려면 라이선스 검토가 필요함.
- 작은 모델일수록 빠르지만, 비슷한 섹션을 구분하는 능력이 먼저 무너짐.

### 2차: 상위 3개 반복 측정 (각 4회 평균)

1회 결과는 운(생성 결과의 무작위성)에 따라 달라질 수 있어서, 게이트를 통과한 3개를 3번 더 돌려 **총 4회 평균**을 냈다.

| 지표 | **`qwen3.5:9b`** | `gemma4:12b` | `qwen2.5:14b` (현재 기본값) |
|---|---|---|---|
| 섹션 혼동 통과율 | 0.857 (96/112) | **0.929** (104/112) | 0.866 (97/112) |
| holdout 통과율 | **0.900** | **0.900** | 0.812 |
| 인용 정확도 | 1.000 | 0.978 | 1.000 |
| 거절률 (문서 밖 20회) | 1.000 | 1.000 | 1.000 |
| 답변률 (문서 안 180회) | 0.978 | 1.000 | 1.000 |
| 키워드 재현율 | 0.926 | **1.000** | 0.961 |
| **VRAM** | **5.34GB** | 7.80GB | 9.69GB |
| **지연 중앙값** | **1.88초** | 5.38초 | 2.83초 |
| 지연 p90 | **3.30초** | 8.52초 | 5.27초 |
| 생성 속도 | **97 tok/s** | 70 tok/s | 67 tok/s |

4회 동안 값이 거의 변하지 않았다(지연 편차 ±0.1초 이내, 혼동 통과율 편차 최대 ±0.02). 따라서 1회 측정 결과도 믿을 만했다.

모델마다 **매번 같은 문항에서** 틀렸다.

| 틀린 문항 | `qwen3.5:9b` | `gemma4:12b` | `qwen2.5:14b` |
|---|---|---|---|
| 강풍이 불 때 기관사 운전 (정답 섹션이 검색에서 안 잡힘) | ❌ | ❌ | ❌ |
| 스크린도어 인터록 무시 버튼 (핵심 설명 "분리" 누락) | ❌ | ✅ | ✅ |
| 단전 후 다음 역까지 갈 수 있을 때 (옆 섹션을 섞어 인용) | ✅ | ✅ | ❌ (4회 중 3회) |
| 단락용 동선 설치 (답이 있는데 "찾을 수 없음") | ❌ | ✅ | ✅ |

### 결론

| 순위 | 모델 | 한 줄 평가 |
|---|---|---|
| **1 (가성비 추천)** | `qwen3.5:9b` | 현재 기본값과 품질이 같은 수준인데 **GPU 메모리 45% 절약**(9.7 → 5.3GB), **응답 34% 빠름**(2.8 → 1.9초). 8GB GPU에서도 돌릴 수 있음 |
| 2 (품질 우선) | `gemma4:12b` | 품질은 가장 좋지만(혼동 0.929, 답변률·키워드 1.0) 가장 느림(5.4초). 속도보다 정확도가 중요할 때의 선택지 |
| 3 | `qwen2.5:14b` | 메모리를 가장 많이 쓰면서 품질 이점이 없음. 교체 대상 |

- `qwen3.5:9b`의 약점은 섹션을 섞는 것이 아니라 **답이 부족한 쪽**(핵심 설명 누락 1문항, 답이 있는데 못 찾음 1문항)이다.
- 기본값 교체(`app/config.py`, `.env.example`의 `LLM_MODEL`)는 아직 하지 않았다.
- Ollama를 0.24.0에서 0.34.4로 올린 뒤 같은 모델(`qwen2.5:14b`)의 품질 차이는 반복 측정 오차 범위(28회 중 1회)였다. 다만 답변이 약 15% 길어져 응답이 조금 느려졌다.
- 측정 중 발견해 고친 채점 문제: 정답을 "바깥" 대신 "밖"으로 표현하면 오답 처리되던 것을 동의어 허용(`"바깥|밖"`)으로 수정.

## 프로젝트 구조

```
app/
  config.py  schemas.py  deps.py  main.py
  ingest/      loader.py(PyMuPDF) cleaner.py chunker.py pipeline.py error_codes.py(2단계 스텁)
  retrieval/   embedder.py vector_store.py bm25.py hybrid.py(RRF) reranker.py router.py
  generation/  prompts.py llm.py selector.py(근거 선택) chat.py(세션·인용 처리)
scripts/  ingest.py ask.py eval.py eval_confusion.py bench_models.py(모델 가성비 비교)
eval/     qa_golden.jsonl  qa_confusion.jsonl  results/
tests/    test_chunker.py test_router.py test_api.py test_selector.py test_llm.py test_eval_confusion.py   (외부 서비스 없이 실행)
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

- [ ] **에러코드 로더 미구현**: `load_error_code_table`이 스텁이라 CSV/XLSX를 건너뜁니다. 에러코드 검색 성능도 측정하지 못했습니다(로드맵 2번).
- [ ] **표 본문 추출 안 됨**: `[표 2-1]` 등 일부 표는 벡터 그래픽이라 텍스트가 없습니다. → VLM/OCR 단계에서 처리합니다(로드맵 4번).
- [ ] **세션이 인메모리**: 서버를 재시작하거나 `/ingest`를 호출하면 대화 이력이 사라집니다. 실사용 전에 Redis 같은 외부 저장소로 옮겨야 합니다.

## 로드맵

1. **코레일 데이터 반영**: `Data/raw` 교체 → `python scripts/ingest.py` → 평가셋 재작성 → `eval.py`로 이 기준선과 비교.
2. **에러코드 표**: `app/ingest/error_codes.py`의 `load_error_code_table` 구현(CSV/XLSX, 컬럼: equipment, maker, code, symptom, cause, action).
   행마다 `doc_type=error_code` 청크가 되고, 라우터가 코드 질의에 정확 매칭 필터를 겁니다.
3. **작업 리포트 자동 생성**: `/report` — 세션 대화를 점검 결과 보고서 템플릿(JSON/Markdown)으로 변환.
4. **VLM**: 사진을 입력받아 `qwen2.5vl:7b` / `gemma3:12b`로 설비명, 증상, 표시 코드를 텍스트로 뽑은 뒤 기존 RAG 질의와 결합.
   매뉴얼 그림(`Data/using/figures`)은 캡션을 만들어 `figures` 컬렉션에 색인하고 도면·부품을 매칭.
5. **UI / 모바일 앱**: 현재 API 계약(`/chat`, `/chat/stream`) 그대로 연결.
