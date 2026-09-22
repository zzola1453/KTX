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
| Python | 3.11 이상 | |
| Docker | Docker Desktop 등 | Qdrant 실행용 |
| [Ollama](https://ollama.com/download) | 최신 | 임베딩·LLM 로컬 실행 |
| GPU | VRAM 16GB 권장 (RTX 4080 SUPER에서 검증) | `qwen2.5:14b` + `bge-m3` 동시 적재. CPU만 쓰면 응답이 매우 느림 |

`pytest`는 위 외부 서비스 없이도 돌아갑니다.

## 빠른 시작

```bash
# 0) 코드 받기
git clone https://github.com/<아이디>/ktx-maint-bot.git
cd ktx-maint-bot

# 1) 인프라
docker compose up -d                       # Qdrant :6333
ollama pull bge-m3 && ollama pull qwen2.5:14b

# 2) 파이썬 가상환경
python -m venv .venv
.venv\Scripts\activate                     # Windows
# source .venv/bin/activate               # macOS / Linux
pip install -e ".[dev]"                   # 재순위화까지 쓰려면 ".[dev,rerank]"

# 3) 설정
copy .env.example .env                    # Windows  (macOS/Linux: cp .env.example .env)
                                          # 필요 시 모델명 등 수정

# 4) 색인 → 서버
python scripts/ingest.py                  # Data/raw/*.pdf 색인. --dry-run: 청킹만 (Data/using/chunks.jsonl 검수용)
uvicorn app.main:app --port 8000          # 문서: http://localhost:8000/docs
```

- 색인할 매뉴얼 PDF는 `Data/raw/`에 둡니다. 색인 결과(`Data/using/`)는 git에 올리지 않으므로 **clone 후 반드시 `ingest.py`를 한 번 실행**해야 합니다.
- `GET /health`로 Qdrant·Ollama 연결과 색인 상태를 확인할 수 있습니다.

CLI:
```bash
python scripts/ask.py "운행 중 열차에서 화재가 발생하면 차장은 어떻게 조치하나요?"
python scripts/ask.py --retrieve-only --mode bm25 "PSD 인터록 무시"
python scripts/eval.py [--generate] [--rerank] [--model qwen2.5:14b] [--no-select]
python scripts/eval_confusion.py [--repeat 2] [--no-select]
pytest
```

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
- `gemma4:12b`는 Ollama 0.24.0에서 받을 수 없어(더 새 버전 필요) 미평가.
- 남은 실패: "강풍이 불 때 기관사 운전" → 정답 2.6.3.1(폭풍우 발생 시 조치 요령)이 **검색 상위 10개에 없음**("강풍" ↔ "폭풍우·풍속" 어휘 차이). 검색 쪽 과제.

세부 결과는 `eval/results/`에 저장됩니다.

⚠️ 평가 질문은 개발자가 문서를 보고 구어체로 바꿔 쓴 것이라 **실제 현장 질의보다 쉬울 수 있습니다**.
코레일 데이터를 받으면 현장 직원이 실제로 한 질문으로 평가셋을 다시 만드는 것을 권장합니다.

## 프로젝트 구조

```
app/
  config.py  schemas.py  deps.py  main.py
  ingest/      loader.py(PyMuPDF) cleaner.py chunker.py pipeline.py error_codes.py(2단계 스텁)
  retrieval/   embedder.py vector_store.py bm25.py hybrid.py(RRF) reranker.py router.py
  generation/  prompts.py llm.py selector.py(근거 선택) chat.py(세션·인용 처리)
scripts/  ingest.py ask.py eval.py eval_confusion.py
eval/     qa_golden.jsonl  qa_confusion.jsonl  results/
tests/    test_chunker.py test_router.py test_api.py test_selector.py   (외부 서비스 없이 실행)
```

## 알려진 이슈 · 할 일

코레일 데이터를 받기 전에 처리할 수 있는 것부터 적었습니다. 근거와 수치는 `Context/MVP_performance.md`에 있습니다.

### 검색·생성

- [ ] **어휘가 다르면 검색이 안 됨**: "강풍이 불 때 기관사 운전"을 물으면 정답 2.6.3.1(폭풍우 발생 시 조치 요령)이 검색 상위 10개 안에 없습니다. 근거 선택 단계로는 고칠 수 없는 검색 문제입니다.
  → 질의 확장용 동의어 사전(강풍↔폭풍우·풍속, 불↔화재, 치었다↔사상 사고)을 만들거나, 상위 섹션 제목을 하위 청크 검색어에 더 강하게 반영합니다.
- [ ] **답이 너무 짧아짐**: 근거 선택을 켠 뒤 "사고 나면 승무원이 제일 먼저 뭘?"에 원문 첫 항목 한 줄만 답합니다. 틀린 답은 아니지만 현장에서는 전체 절차를 같이 주는 편이 낫습니다.
  → 프롬프트를 조정하고, 키워드 재현율(0.967 → 0.933)이 회복되는지 확인합니다.
- [ ] **재순위화 미측정**: `reranker.py`는 있지만 성능을 재지 않았습니다.
  → `pip install -e ".[dev,rerank]"` 후 `python scripts/eval.py --rerank --generate`로 Hit@1과 섹션 혼동 통과율이 오르는지 봅니다.

### 평가

- [ ] **자동 지표가 느슨함**: 인용 정확도는 근거 여러 개 중 하나만 맞아도 정답으로 칩니다. 지금까지는 감점된 문항만 원문과 대조했으므로, 감점되지 않은 문항에도 오류가 숨어 있을 수 있습니다.
  → 45문항 전체 답변을 사람이 원문과 대조해 상황·주체·출처가 맞는지 채점합니다.
- [ ] **q25 정답 범위**: `eval/qa_golden.jsonl`의 q25 정답이 서울교통공사(2.4.4.10) 하나뿐입니다. 한국철도공사 섹션(2.4.2.1)도 정답에 넣을지 검토해야 합니다.
- [ ] **다중 턴 평가 없음**: 후속 질문("그럼 서울교통공사는?")은 수동으로 1건만 확인했습니다. → 세션 단위 평가셋을 추가합니다.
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
