# 로컬 LLM 기반 RAG 정비 지원 챗봇 — MVP 플랜

## 목차

1. [Context](#1-context)
2. [임시 데이터 분석](#2-임시-데이터-분석-dataraw비상시조치pdf)
3. [아키텍처](#3-아키텍처)
4. [수집(Ingestion) 상세](#4-수집ingestion-상세)
5. [프로젝트 구조](#5-프로젝트-구조)
6. [구현 순서](#6-구현-순서)
7. [향후 로드맵](#7-향후-로드맵-mvp-이후)
8. [검증](#8-검증)

---

## 1. Context

**제안서** (`dfaft proposal/draft.jpg`): *"생성형 AI 기반 건축설비 긴급 보수 및 유지관리 지원 챗봇"*

| # | 핵심 기능 |
|---|---|
| ① | 에러코드/증상 입력 → 원인·조치 답변 |
| ② | 사진 분석 (VLM) |
| ③ | 사내 지식베이스 (정비 지침서·사양서·수리 보고서) |
| ④ | 작업 리포트 자동 생성 |

**요구사항**
- RAG, 로컬 LLM (Ollama), 벡터DB 검색, 이후 VLM 확장
- 코레일 데이터가 늦어져 임시로 `Data/raw/비상시조치.pdf` 사용

**결정 사항**
- MVP는 **API만** (FastAPI, UI 없음)
- 에러코드 데이터는 **보류**하되, 나중에 바로 넣을 수 있게 구조는 미리 잡아 둔다

---

## 2. 임시 데이터 분석 (`Data/raw/비상시조치.pdf`)

### 파일 특성
- Adobe Illustrator로 만든 PDF (2020년)
- 폰트에 ToUnicode 매핑이 있어 한글 텍스트 추출이 잘 됨 (표준 라이브러리로 **약 17만 자** 추출 확인)
- 스캔본이 아니므로 **OCR 불필요**

### 내용
기관사 교육 교재

- **1장** 인적 오류
- **2장** 비상시 조치
  - 기관사 안전 수칙, 철도 사고, 사고 조치, 열차 방호, 사상 사고, 자연재해
  - 이례 상황: 테러 · 전차선 단전 · 객실 비상 통화 · PSD 장애 · 열차 방호 장치

### 평가

| 구분 | 내용 |
|---|---|
| ✅ 장점 | `2.3.4.1 열차 화재 발생 시 조치`처럼 번호 붙은 제목 아래 **"상황 → 조치 절차"** 구조 → 절차형 질의응답 검증에 적합 |
| ✅ 장점 | 표(`[표 2-1]` 등)와 그림 설명(`[그림 2-5]` 등) 포함 |
| ✅ 장점 | 한국철도공사 / 서울교통공사 규정이 섞여 있음 → 출처 기관을 **메타데이터로 구분**할 가치 있음 |
| ⚠️ 한계 | 건축설비(냉난방·환기·위생) 도메인이 아니고 **에러코드 없음** |
| ⚠️ 한계 | 반복 머리글·꼬리글(`비상시 조치`, `인적 오류`, 쪽번호 `1-3·`) 혼입 |
| ⚠️ 한계 | 일부 문단 순서 뒤바뀜, 그림 30개는 이미지로만 존재 |

> **결론:** 파이프라인 검증용으로는 유의미함 (청킹, 검색, 출처 인용, 평가).
> 도메인에 종속되지 않게 만들어 두고, 코레일 데이터가 오면 `Data/raw`만 교체한다.

---

## 3. 아키텍처

```
[Client/curl] → FastAPI ─┬─ /chat ──→ QueryRouter → HybridRetriever → Reranker → PromptBuilder → Ollama LLM → 답변 + 출처
                         │                              ├ Qdrant (dense, bge-m3)
                         │                              └ BM25 (kiwipiepy 형태소)   → RRF 결합
                         │
                         └─ /ingest → Loader(PyMuPDF) → Cleaner → SectionChunker → Embedder(Ollama bge-m3) → Qdrant + BM25 인덱스
```

### 구성 요소

| 구성 요소 | 선택 | 비고 |
|---|---|---|
| **LLM** | Ollama `qwen3:14b` (Q4, 약 9GB) | 한국어 성능 좋음. 모델명은 `.env`에서 변경 가능, `gemma3:12b`와 비교. GPU(RTX 4080 SUPER 16GB)에 임베딩 모델과 함께 탑재 |
| **임베딩** | Ollama `bge-m3` | 다국어, 한국어 강함, 1024차원 |
| **벡터DB** | Qdrant (Docker) | 메타데이터 필터링(기관, 문서종류, 설비, 에러코드), 이후 sparse/이미지 벡터 컬렉션 추가 용이 |
| **하이브리드 검색** | dense + BM25(kiwipiepy) → RRF | 에러코드(`E5`, `CH05`)나 고유 용어(`PSD`, `단락용 동선`)는 정확 일치가 필요해 키워드 검색 필수 |
| **Reranker** | `BAAI/bge-reranker-v2-m3` | sentence-transformers, 로컬. 상위 20개 → 5개. 설정으로 on/off |
| **QueryRouter** | 정규식 | 에러코드 패턴 감지 시 `error_code` 메타데이터 필터 / BM25 가중치 적용. 지금은 코드 경로만, 데이터는 보류 |

### 생성 규칙
- 검색된 **근거로만** 답변. 근거가 없으면 `"매뉴얼에서 찾을 수 없음"`
- 답변마다 `[출처: 섹션번호 제목, p.N]` 부착
- 안전 관련 답변에는 **"현장 규정 우선"** 경고 삽입
- 대화 이력은 세션별로 메모리에 **최근 N턴**만 보관

---

## 4. 수집(Ingestion) 상세

| 단계 | 모듈 | 처리 내용 |
|---|---|---|
| 1 | **Loader** | PyMuPDF로 페이지별 텍스트 + 블록 좌표 추출. 블록을 (y, x) 순으로 정렬해 문단 순서 보정 |
| 2 | **Cleaner** | 반복 머리글·꼬리글, 쪽번호 패턴(`^\d-\d+·`, `·\d-\d+`) 제거. 줄바꿈으로 끊긴 단어 병합 |
| 3 | **SectionChunker** | `^\d+(\.\d+){1,3}\s` 제목 기준 계층 분할. 청크 약 500~800 토큰, overlap 100 토큰. 청크 앞에 섹션 경로(`2장 > 2.3 사고의 조치 > 2.3.4 열차 화재`)를 붙여 임베딩 |
| 4 | **메타데이터** | 아래 표 참고 |
| 5 | **그림** | `Data/using/figures/`에 페이지 번호와 함께 추출만 해 둠 → VLM 단계에서 캡션 생성·색인 |
| 6 | **에러코드 로더** | 인터페이스만 정의, 구현 보류 (스키마: 설비, 제조사, 코드, 증상, 원인, 조치) |

### 메타데이터 필드

| 필드 | 설명 |
|---|---|
| `doc_id` | 문서 ID |
| `source_file` | 원본 파일명 |
| `page` | 페이지 번호 |
| `section_no` | 섹션 번호 |
| `section_path` | 섹션 계층 경로 |
| `org` | `한국철도공사` / `서울교통공사` / `공통` |
| `doc_type` | `manual` \| `error_code` \| `repair_report` |
| `has_table` | 표 포함 여부 |
| `figure_refs` | 참조 그림 목록 |

---

## 5. 프로젝트 구조

```
KTX/
├─ docker-compose.yml        # qdrant (ollama는 Windows 네이티브 설치 권장)
├─ .env.example              # OLLAMA_URL, LLM_MODEL, EMBED_MODEL, QDRANT_URL, RERANK_ON
├─ pyproject.toml            # fastapi, uvicorn, pymupdf, qdrant-client, ollama,
│                            # kiwipiepy, rank-bm25, sentence-transformers, pydantic-settings
├─ app/
│  ├─ main.py                # FastAPI: /health, /ingest, /chat, /chat/stream(SSE)
│  ├─ config.py
│  ├─ schemas.py
│  ├─ ingest/
│  │  ├─ loader.py
│  │  ├─ cleaner.py
│  │  ├─ chunker.py
│  │  └─ pipeline.py
│  ├─ retrieval/
│  │  ├─ embedder.py
│  │  ├─ vector_store.py
│  │  ├─ bm25.py
│  │  ├─ hybrid.py
│  │  ├─ reranker.py
│  │  └─ router.py
│  └─ generation/
│     ├─ prompts.py
│     ├─ llm.py
│     └─ chat.py
├─ scripts/
│  ├─ ingest.py
│  ├─ ask.py                 # CLI
│  └─ eval.py
├─ eval/
│  └─ qa_golden.jsonl        # PDF 기반 질문, 정답 섹션, 모범 답안 40~50개
├─ Data/
│  ├─ raw/
│  └─ using/                 # 정제된 청크 JSONL, 그림
└─ tests/
   ├─ test_chunker.py
   ├─ test_router.py
   └─ test_api.py
```

---

## 6. 구현 순서

- [ ] **1. 환경 준비**
  ```bash
  ollama pull qwen3:14b
  ollama pull bge-m3
  docker compose up qdrant
  # Python 3.13 가상환경 생성
  ```
- [ ] **2. 수집 파이프라인** 작성 → `Data/using/chunks.jsonl` 육안 검수 (섹션 경로 정확성, 머리글 잡음 여부)
- [ ] **3. 색인** — Qdrant 컬렉션 `manuals` + BM25 피클 생성
- [ ] **4. 검색 모듈** (하이브리드, RRF, rerank) → `scripts/ask.py`로 검색 결과 확인
- [ ] **5. 생성 모듈** (프롬프트, 출처 인용, 모르면 모른다고 답하기) → FastAPI 엔드포인트
- [ ] **6. 평가** — 평가셋 작성 + `eval.py`
  - 검색: Hit@5 · MRR
  - 답변: 출처 정확도 + 수동 5점 척도
  - 비교: `dense 단독` vs `하이브리드` vs `하이브리드 + rerank`

---

## 7. 향후 로드맵 (MVP 이후)

| 단계 | 내용 |
|---|---|
| **2단계** | 코레일 데이터로 교체, 에러코드 표 로더 구현. 작업 리포트 자동 생성(`/report`: 대화 이력 → 점검 결과 보고서 템플릿 JSON/Markdown) |
| **3단계 (VLM)** | `/chat`에서 이미지 수신. Ollama `qwen2.5vl:7b` 또는 `gemma3:12b`로 이미지를 텍스트(설비명, 증상, 표시된 코드)로 변환 → 기존 RAG 질의와 결합. 매뉴얼 그림은 VLM 캡션을 만들어 `figures` 컬렉션에 색인, 도면·부품 매칭 |
| **4단계** | 모바일 앱 또는 웹 UI (제안서의 동아대 연계 항목) |

---

## 8. 검증

### 단위 테스트 (pytest)
- **청커**: 제목 인식, 머리글 제거
- **라우터**: 에러코드 정규식
- **API**: 스키마

### 종단간 테스트
```bash
python scripts/ingest.py
uvicorn app.main:app
curl -X POST /chat -d '{"question":"운행 중 열차에서 화재가 발생하면 어떻게 조치하나요?"}'
```

| 질문 유형 | 기대 결과 |
|---|---|
| 문서 내 질문 (열차 화재 조치) | 답변에 **2.3.4.3** 섹션 인용 포함 |
| 문서 밖 질문 (예: `LG 에어컨 CH05`) | `"찾을 수 없음"` 응답 |

### 정량 평가
- `python scripts/eval.py` → 목표 **Hit@5 ≥ 0.8**
- 결과표를 남겨 이후 코레일 데이터와 비교하는 **기준선**으로 사용
