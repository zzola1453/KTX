# 아키텍처 — 코레일챗 (ko-chat)

> 기준: `kkh` 브랜치 658b716 · 작성일 2026-11-02
> 기능 단위 설명은 [`FEATURE_SPEC.md`](FEATURE_SPEC.md). 개발 명령어·주의점은 루트 `CLAUDE.md`.

## 1. 시스템 구성

```mermaid
flowchart LR
    subgraph Client[브라우저 · 사내망]
        UI["index / library / training / estimate / admin<br/>(순수 HTML·JS, CDN 없음)"]
    end

    subgraph Server[Windows 서버 PC]
        API["FastAPI<br/>app/main.py :8000"]
        SVC["ChatService<br/>app/generation/chat.py"]
        SRV["services/<br/>estimate · library · training · media · safety · logs"]
        ING["ingest/pipeline.py"]
        FS[("Data/raw — 원본 자료<br/>Data/using — 색인·세션·로그·보고서")]
    end

    subgraph Local[로컬 외부 서비스]
        OL["Ollama :11434<br/>LLM qwen2.5 · bge-m3 · (VLM)"]
        QD["Qdrant :6333<br/>(127.0.0.1 전용)"]
    end

    UI -- "fetch / SSE" --> API
    API --> SVC
    API --> SRV
    API --> ING
    SVC --> OL
    SVC --> QD
    SVC --> FS
    SRV --> OL
    SRV --> FS
    ING --> OL
    ING --> QD
    ING --> FS
```

| 계층 | 기술 |
|---|---|
| 화면 | 순수 HTML/CSS/JS (`app/static/`), SSE는 `fetch`로 직접 파싱(POST라 EventSource 불가) |
| API | FastAPI + sse-starlette, 동기 작업은 `run_in_threadpool` |
| LLM·임베딩 | Ollama (`qwen2.5:7b`/`14b`, `bge-m3`, 선택 `qwen2.5vl:7b`), STT는 faster-whisper(선택) |
| 벡터 DB | Qdrant (Docker 또는 Windows 실행 파일) |
| 키워드 검색 | rank-bm25 + kiwipiepy 형태소 분석 (pickle 저장) |
| 문서 처리 | PyMuPDF, python-docx, openpyxl |
| 세션 | sqlite3 (`Data/using/sessions.db`) |
| 설정 | pydantic-settings (`.env` → `app/config.py`) |

## 2. 디렉터리 구조

```
app/
├─ main.py            FastAPI 진입점: 라우트, 정적 마운트(/static, /files), warm-up, 업로드·재색인 락
├─ config.py          Settings (모델·주소·top_k·경로), get_settings() lru_cache
├─ deps.py            서비스 조립 단일 지점: build_retriever / build_service / get_service / reset_service
├─ schemas.py         Chunk, Source, Case, Chat/Feedback/Grade/Handover/Library 요청·응답 (공통 계약)
├─ ingest/            색인 경로
│  ├─ loader.py       PDF 블록·캡션·그림 / Markdown / docx / txt 로드
│  ├─ cleaner.py      반복 머리글 제거, 한글 줄바꿈 복원
│  ├─ chunker.py      번호 제목 기반 섹션 분할 (SectionTracker), 1000자 분할 + 겹침
│  ├─ error_codes.py  CSV/XLSX 로더: 고장코드·고장이력·용어집·일반 표
│  └─ pipeline.py     run(전체) / add_file / remove_file, 변경 섹션 추적
├─ retrieval/         검색 경로
│  ├─ router.py       질문 분류(report/error_code/meta/clarify/manual), 기관 힌트, 양식 선택
│  ├─ embedder.py     bge-m3 (EMBED_ON_CPU 지원)
│  ├─ vector_store.py Qdrant 래퍼 + 조건 필터
│  ├─ bm25.py         BM25 인덱스 (kiwi 토큰화)
│  ├─ synonyms.py     BM25 질의 동의어 확장 (Data/synonyms.json)
│  ├─ hybrid.py       HybridRetriever: RRF 융합, prefer_org, search_cases, find_error_code, glossary
│  └─ reranker.py     cross-encoder 재순위 (선택, sentence-transformers)
├─ generation/        생성 경로
│  ├─ chat.py         ChatService(prepare/answer/stream), SessionStore, 인용 파싱·교정, 섹션 병합
│  ├─ selector.py     EvidenceSelector: LLM JSON 스키마로 근거 최대 3개 선택 (fail-open)
│  ├─ prompts.py      SYSTEM_PROMPT, NOT_FOUND, RETRY/REPORT/GENERAL_REPORT 프롬프트, meta_answer
│  ├─ llm.py          Ollama 클라이언트 (keep_alive, num_ctx, 한자 섞임 제거)
│  └─ report.py       docx 양식 채우기 → .docx + .md, 인수인계서, 7일 보관
├─ services/          채팅 외 기능
│  ├─ estimate.py     견적 검토 (품셈 매칭·금액 계산·판정·경향·실정보고서)
│  ├─ library.py      자료실 트리, 경로 검증(safe_path), 검수 저장, 출처 URL 생성
│  ├─ training.py     시나리오 로드·채점
│  ├─ media.py        VLM 사진 설명, STT
│  ├─ safety.py       고위험 작업·근거 부족 경고
│  └─ logs.py         감사·피드백 jsonl, 관리자 통계
├─ static/            화면 (index·library·training·estimate·admin + common.js, style.css)
└─ templates/report_template.docx

scripts/   ingest.py · ask.py · eval.py · eval_confusion.py · make_forms.py · start.ps1
eval/      qa_golden.jsonl · qa_confusion.jsonl · qa_synthetic.jsonl  (결과 → eval/results/)
tests/     외부 서비스 없이 실행 (Retriever·LLM 가짜 객체)
Data/
├─ raw/        원본 (PDF, pumsem/{rail,building}, synthetic/{manuals,tables,forms,images,training,pumsem,pumsem_building,quotes}, uploads/)
├─ using/      생성물 — chunks.jsonl, bm25.pkl, figures/, sessions.db, audit.jsonl, feedback.jsonl,
│              changes.json, reports/, estimates/   (git 미추적)
├─ review/     review.json — 사람이 한 검수 결과 (git 추적)
└─ synonyms.json
```

## 3. 색인 경로

```mermaid
flowchart LR
    RAW["Data/raw/**"] --> SEL{확장자}
    SEL -- ".pdf" --> PDF["load_pdf → cleaner → chunk_pages<br/>+ extract_figures"]
    SEL -- ".md" --> MD["chunk_markdown<br/>(# 장 / ## N.N 절, 그림 → figure_refs)"]
    SEL -- ".csv .xlsx" --> TB["TABLE_LOADERS<br/>error_codes · failure_history · glossary · load_any_table"]
    SEL -- ".docx .txt" --> DOC["load_docx / load_text → chunk_pages"]
    REP["Data/using/reports/*/*.md"] --> RC["load_report (repair_report)"]
    PDF & MD & TB & DOC & RC --> CH["Chunk[]"]
    CH --> UPD["mark_updated<br/>섹션 해시 비교 → updated, changes.json"]
    UPD --> EMB["bge-m3 임베딩"] --> QD[("Qdrant 컬렉션")]
    UPD --> BM[("bm25.pkl")]
    UPD --> JS[("chunks.jsonl")]
```

- 제외 폴더: `forms`, `images`, `training`, `quotes` (화면이 직접 읽음), `README.*`.
- **전체 색인**(`pipeline.run`)은 Qdrant 컬렉션을 재생성 → 그동안 검색 중단. 그래서 `/ingest`는 localhost만.
- **단일 파일**(`add_file`/`remove_file`)은 해당 파일 청크만 교체. `_ingest_lock`으로 직렬화 후 `reset_service()`가 BM25를 다시 읽는다(세션 유지).
- `doc_type`: `manual` · `error_code` · `repair_report` · `glossary`. 일반 검색은 `manual`·`error_code`만, 나머지는 전용 메서드로만 조회.

### 청킹 규칙 (`chunker.py`)

1. 번호 제목(`2.3.4.3`)으로 섹션 분리. `SectionTracker.accept`가 번호 역행·장 건너뜀을 걸러 본문 숫자·목차 반복 오인 방지.
2. 항목 기호로 시작하지 않고 앞 문단이 `.`/`:`로 안 끝나면 이어지는 줄로 합침.
3. `section_path`의 기관명 → `org` 메타데이터.
4. 긴 섹션은 문단 경계에서 1000자 이하로 나누고 마지막 문단 겹침.
5. 번호 제목이 없는 문서는 앞머리 섹션 하나로 모아 1000자씩.

## 4. 질의 경로

```mermaid
sequenceDiagram
    autonumber
    participant UI as 브라우저
    participant API as main.py
    participant CS as ChatService
    participant RT as router
    participant HR as HybridRetriever
    participant SE as EvidenceSelector
    participant LLM as Ollama LLM

    UI->>API: POST /chat/stream {question, session_id, image?}
    API->>CS: with_photo (image → VLM 설명 결합)
    API->>CS: stream()
    CS->>CS: fix_terms (음성·오타 교정)
    CS->>RT: route(question)
    alt meta / clarify
        RT-->>CS: 고정 답변 (검색·LLM 없음)
    else error_code (표에 있음)
        CS->>HR: find_error_code + manual_ref 섹션
        HR-->>CS: 표 행 → 답변 조립 (LLM 없음)
    else manual / report
        CS->>CS: _search_query (후속 질문이면 직전 질문 결합)<br/>report면 LLM이 검색어 변환
        CS->>HR: retrieve (dense + BM25(동의어) → RRF → rerank? → prefer_org)
        HR-->>CS: 상위 hits
        CS->>CS: merge_sections (같은 절 청크 병합, 2k개 받아 k개로)
        CS->>SE: select (상황·기관·주체 일치 근거 ≤3)
        SE-->>CS: 선택 hits (실패·빈 결과면 원래 hits, weak=true)
        CS->>CS: 근거 합계 6000자 한도 (num_ctx 초과 방지)
        CS->>LLM: SYSTEM_PROMPT + 최근 4턴 + <근거>
        LLM-->>CS: token stream (fix_cites로 [n] 교정)
        opt 근거 있는데 NOT_FOUND
            CS->>LLM: RETRY_PROMPT 1회
        end
    end
    CS-->>API: sid, route, hits, token generator
    API-->>UI: SSE meta → token* →
    API->>API: _finish: cited_hits → sources, is_found,<br/>safety warnings, search_cases, save_report(report), audit log
    API-->>UI: SSE sources {found, sources, file, warnings, cases}
```

### 응답 계약에 묶인 지점 (함께 고쳐야 함)

| 변경 대상 | 같이 깨지는 곳 |
|---|---|
| `prompts.py` 규칙 4 (인용 `[n]` 표기) | `chat.cite_numbers`, `app.js citeNums`, `sources` 필터링, `citation_*` 평가 지표 |
| `prompts.py` 규칙 2 (`NOT_FOUND` 문구) | `chat.is_found` → `found`, 화면 '찾을 수 없음' 박스, 거절률 지표 |
| `router.VAGUE_RE` / `SPECIFIC_RE` | 평가 질문이 clarify로 빠지는지 확인 |
| `Data/synonyms.json` | 매뉴얼에 이미 있는 말을 넣으면 옆 섹션이 끌려와 Hit@1 하락 |
| `schemas.py` | API·화면·수집 트랙 공통 — 변경 시 합의 |

## 5. 보조 경로

### 보고서 생성

```
route.kind="report" → 검색어 변환(REPORT_SEARCH_PROMPT) → 검색·근거 선택
 → LLM: 제목·발생 개요·조치 현황 (사용자 진술만)
 → manual_section: '3. 매뉴얼상 조치 기준' = 근거 원문 그대로
 → report.save_report: 양식(F0x) docx 채움 → Data/using/reports/<id>/{.docx,.md}
 → 다음 전체 재색인 때 repair_report로 색인 (유사 사례로 재사용)
```

### 견적 검토

```
견적서(xlsx/csv) → read_quote (머리글 매핑 HEAD)
 → candidates (bigram 유사도) → match (기억 → 단일 후보 → LLM 선택)
 → load_standards(최신 연도): 품셈 × 노임 × 자재 → 단위당 노무/재료/경비(+공구손료 3%)
 → lump_qty (1식 항목 수량 추출) → 차이율 → judge (허용오차)
 → Data/using/estimates/<id>.json + history.jsonl → trends / F06 실정보고서
```

LLM은 공종 매칭에만 쓰고 금액은 전부 코드가 계산한다.

## 6. 서비스 조립과 상태

- `deps.build_service`가 `LLM` → `EvidenceSelector`(SELECT_ON) → `HybridRetriever(Embedder, VectorStore, BM25Index+Synonyms, Reranker?)` → `ChatService`를 조립. API·CLI·평가·테스트가 모두 이 함수를 사용.
- 서버는 `get_service()` 싱글턴(락) + sqlite `SessionStore`. CLI·평가·테스트는 `:memory:` 세션.
- 서버 시작 시 백그라운드 `_warm_up`이 임베딩·LLM을 같은 `num_ctx`로 미리 로드.

| 상태 | 위치 | 수명 |
|---|---|---|
| 벡터 색인 | Qdrant `manuals` 컬렉션 | 재색인까지 |
| BM25·청크 | `Data/using/bm25.pkl`, `chunks.jsonl` | 재색인까지 |
| 대화 맥락 | `sessions.db` (4턴, 1000세션 LRU) | 서버 재시작 후 유지 |
| 대화 목록 | 브라우저 localStorage `ko-chat:v1` | 브라우저별 |
| 감사·피드백 | `audit.jsonl`, `feedback.jsonl` | 누적 |
| 보고서 | `Data/using/reports/<id>/` | 7일 |
| 견적 결과·이력 | `Data/using/estimates/` | 누적 |
| 검수 결과 | `Data/review/review.json` | git 추적 |

## 7. 주요 설정 (`.env`)

| 키 | 기본값 | 설명 |
|---|---|---|
| `OLLAMA_URL` / `QDRANT_URL` | `http://127.0.0.1:…` | `localhost` 금지 (Windows IPv6 시도로 연결마다 ~2초) |
| `LLM_MODEL` | `qwen2.5:14b` | 8GB GPU는 `qwen2.5:7b` |
| `EMBED_MODEL` / `EMBED_ON_CPU` | `bge-m3` / `false` | 8GB GPU는 `true` (LLM과 VRAM 경합 방지) |
| `KEEP_ALIVE` | `24h` | 모델 상주 시간 |
| `LLM_NUM_CTX` | `8192` | 근거 6000자 + 이력 4턴 기준 |
| `RETRIEVE_TOP_K` / `FINAL_TOP_K` / `RRF_K` | 20 / 5 / 60 | 검색 폭 |
| `RERANK_ON` | `false` | cross-encoder 재순위 (`.[rerank]` 필요) |
| `SELECT_ON` | `true` | 근거 선택 단계 |
| `VLM_MODEL` / `STT_MODEL` | `qwen2.5vl:7b` / `small` | 사진·음성 (선택) |

## 8. 배포 구성

```
[직원 PC 브라우저] ──http──▶ [서버 PC 0.0.0.0:8000 uvicorn]
                                   │ 127.0.0.1
                                   ├──▶ Ollama :11434 (GPU)
                                   └──▶ Qdrant :6333 (외부 비노출)
```

- 실행: `scripts/start.ps1` (Qdrant 기동 + uvicorn 사내망 바인딩).
- 실데이터 교체: `Data/raw/synthetic/` 삭제 → 코레일 자료 배치 → `python scripts/ingest.py` → `scripts/eval.py`로 기준선 비교.
