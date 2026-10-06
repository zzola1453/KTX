# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 개요

설비 긴급 보수·유지관리 지원 챗봇 MVP. 사내 매뉴얼을 RAG로 검색하고 **로컬 LLM(Ollama)** 이 근거를 인용해 답한다. 외부 LLM API는 쓰지 않는다.

현재 데이터는 코레일 데이터 수령 전 임시 검증용 `Data/raw/비상시조치.pdf`(철도차량운전면허 표준교재)다. 코드는 도메인 비종속이므로 `Data/raw`만 교체하고 재색인하면 된다. 상세 배경·평가 수치는 `README.md`, `Context/MVP_temp.md`(플랜), `Context/MVP_performance.md`(성능 분석)에 있다.

## 필수 사전 조건

외부 서비스 두 개가 떠 있어야 색인·질의가 동작한다.

```bash
docker compose up -d                              # Qdrant :6333
ollama pull bge-m3 && ollama pull qwen2.5:14b     # 임베딩 + LLM
```

`pytest`는 외부 서비스 없이 돈다(Retriever·LLM을 가짜로 대체).

## 명령어

```bash
pip install -e ".[dev]"                # 재순위화까지 쓰려면 ".[dev,rerank]"

python scripts/ingest.py               # Data/raw 전체 색인 (Qdrant + BM25 + chunks.jsonl)
python scripts/ingest.py --dry-run     # 청킹만 (Ollama·Qdrant 불필요, 청크 검수용)
python scripts/ingest.py --no-figures  # 그림 추출 생략

uvicorn app.main:app --port 8000       # 채팅 UI http://localhost:8000/ , API 문서 /docs

python scripts/ask.py "질문"                               # 검색 + 생성
python scripts/ask.py --retrieve-only --mode bm25 "질문"   # mode: hybrid|dense|bm25

python scripts/eval.py                          # 검색만 (dense/bm25/hybrid 비교)
python scripts/eval.py --generate               # + 생성 평가 (50문항, 수 분 소요)
python scripts/eval.py --generate --model qwen3.5:9b  # 모델 비교는 항상 근거 선택 포함 (--no-select 쓰지 않음)
python scripts/eval_confusion.py --repeat 2     # 섹션 혼동 평가
python scripts/eval_confusion.py --no-select --label baseline
python scripts/eval_colloquial.py               # 구어체·후속·주제 전환 검색 평가 (--no-rewrite 기준선, --generate 생성 포함)
python scripts/bench_models.py --models qwen3.5:9b,gemma4:12b  # 모델 가성비 비교 (품질·VRAM·지연, 근거 선택 ON 고정)

pytest
pytest tests/test_chunker.py::test_이름          # 단일 테스트
```

출처 정확성은 `citation_acc`(하나라도 맞으면 통과)보다 `citation_precise`(표시되는 출처 전부가 정답)와 `no_cite_marks_rate`로 본다. 평가 결과는 `eval/results/`에 타임스탬프 JSON(+ `eval.py`는 Markdown도)으로 저장된다.

## 아키텍처

### 질의 경로 (`ChatService.prepare` → `app/generation/chat.py`)

```
질문 → route()          에러코드 정규식 감지 → Route(kind, dense/sparse 가중치, Qdrant 필터 conditions, org_hint)
                        인사·감사·챗봇 자체 질문은 kind="meta" → 검색·LLM 없이 prompts.meta_answer() 고정 답변
                        일반어(설비·고장)만 있고 구체 설비 어휘가 없으면 kind="clarify" → CLARIFY_ANSWER로 되묻고 세션에 남김
                        (VAGUE_RE/SPECIFIC_RE를 고치면 평가 질문이 clarify로 빠지지 않는지 확인할 것)
     → search_queries() QueryRewriter(rewriter.py)가 구어체 질문에서 핵심만 뽑아 매뉴얼 용어로 바꾸고(섹션 제목 목록을 프롬프트에 넣음)
                        후속 질문 여부(followup)를 판정한다. 후속이면 직전 사용자 질문을 붙인다 — 새 주제에 붙이면 직전 주제 섹션이 섞인다.
                        [원래 질문, 재작성 질의] 둘 다 검색해 RRF(원래 질문 가중치 REWRITE_ORIG_WEIGHT=0.7)로 합친다.
                        재작성만 쓰면 LLM이 지어낸 말·잘못 고른 제목에 끌려간다. 실패·REWRITE_ON=false면 _search_query 정규식 휴리스틱
                        (FOLLOWUP_RE/DOMAIN_RE). 후속 질문이면 근거 선택·답변 프롬프트에도 "(앞 질문: …)"을 적는다(7b가 이력만으론 못 이음)
     → HybridRetriever  dense(Qdrant/bge-m3) + BM25(kiwipiepy) → RRF(k=60) → (선택) cross-encoder rerank
                        BM25 질의만 Data/synonyms.json으로 확장(synonyms.py, "불/NNG"처럼 품사 지정 가능). 재색인 불필요.
                        매뉴얼에 이미 나오는 말은 넣지 말 것 — 정전→단전을 넣었더니 옆 섹션이 끌려와 hybrid Hit@1이 떨어졌다
                        → org_hint가 있으면 prefer_org로 다른 기관 섹션만 뒤로 민다(지목 기관을 앞으로 끌면 무관한 섹션이 올라옴)
     → EvidenceSelector LLM이 JSON 스키마로 상위 근거 중 상황·기관·주체가 맞는 것만 최대 3개 선택
     → 프롬프트 조립     SYSTEM_PROMPT + 최근 4턴 이력 + <근거> 블록
     → LLM.chat/stream
```

### 설계상 알아둘 점

- **근거 선택(`selector.py`)이 이 프로젝트의 핵심 개선점.** 비슷한 섹션(터널/승강장, 한국철도공사/서울교통공사)을 LLM이 섞어 답하는 문제를 잡는다. 섹션 혼동 통과율 0.64 → 0.93. 실패하거나 빈 선택이면 원래 hits를 그대로 통과시킨다(fail-open). `SELECT_ON=false`로 끌 수 있다.
- **질의 재작성(`rewriter.py`)은 구어체 대응의 핵심.** 동의어 사전은 적어 둔 말만 바꾸므로 "앞에 사람이 뛰어들었어요"(→사상 사고) 같은 말바꿈은 LLM이 맡는다. 구어체 검색 Hit@5 0.60 → 0.88, 생성 통과율 0.56 → 0.76 (qwen2.5:14b). 대신 질문당 지연 약 +1초. 프롬프트는 `eval/qa_colloquial.jsonl`의 dev만 보고 고치고 holdout으로 확인할 것. 정돈된 질문(golden)은 citation_precise가 약간 내려간다(0.933→0.889, 재작성기가 엉뚱한 섹션 제목을 고른 q05 등).
- **인용 기반 출처 필터링.** LLM 답변의 `[n]` 표기(`[1-2]` 범위, `[1, 2]` 나열 포함 — `chat.cite_numbers`와 `app.js`의 `citeNums`를 함께 고칠 것)를 파싱해 실제로 인용된 근거만 `sources`에 넣는다(`cited_hits`). `found` 여부는 답변이 `NOT_FOUND` 상수로 시작하는지로 판정한다(`is_found`). 즉 **`prompts.py`의 규칙 4(인용 표기)와 규칙 2(NOT_FOUND 문구)를 바꾸면 API 응답 계약과 평가 지표가 같이 깨진다.**
- **서비스 조립은 `app/deps.py` 한 곳.** API·CLI·평가 스크립트가 모두 `build_service` / `build_retriever`를 쓴다. 새 컴포넌트는 여기에 연결한다. 재색인 후에는 `reset_service()`가 BM25 인덱스를 다시 읽는다(세션 이력도 초기화됨).
- **세션은 인메모리**(`SessionStore`, 최근 4턴, 최대 1000세션 LRU). 서버 재시작 시 사라진다.
- **VRAM 8GB 환경**: LLM과 bge-m3가 GPU에서 서로 밀어내며 질문마다 재로딩된다. `EMBED_ON_CPU=true` + `LLM_MODEL=qwen2.5:7b`. `KEEP_ALIVE`(기본 24h)와 서버 시작 시 `_warm_up`이 모델을 미리 올린다(warm-up의 `num_ctx`가 질문과 다르면 첫 질문에서 재로딩됨).
- **`/ingest`는 localhost만 허용**(사내망 배포 시 재색인 중 전체 검색 중단 방지). Windows 서버는 `scripts/start.ps1`로 실행.
- **에러코드 경로는 스텁 상태.** 라우터·스키마·Qdrant 필터·테스트는 준비돼 있으나 `load_error_code_table`(`app/ingest/error_codes.py`)이 미구현이라 CSV/XLSX는 건너뛴다. 구현 시 행마다 `doc_type="error_code"` 청크를 만들면 `route(has_error_code_docs=True)`가 정확 매칭 필터를 건다.

### 웹 UI (`app/static/`, 코레일챗 / ko-chat)

빌드 도구·외부 CDN 없는 순수 HTML/CSS/JS(사내망 대비). `GET /`가 `index.html`을 주고, `/chat/stream` SSE를 `fetch`로 직접 파싱한다(EventSource는 POST 불가).
- 대화 목록은 브라우저 localStorage(`ko-chat:v1`), 대화 맥락은 서버 세션(`session_id`)에 있다. 서버를 재시작하면 목록은 남지만 맥락은 끊긴다.
- 답변의 `[n]` 칩은 `Source.ref`로 출처 카드와 연결된다. 출처 카드는 `/files/<원본>#page=N`으로 원문 PDF 쪽을 연다(`/files`는 `Data/raw` 정적 마운트).
- `GET /debug`는 개발자용 추론 과정 화면(`debug.html`)이다. `POST /debug/trace`가 `ChatService.trace()`로 단계별 중간 결과(재작성, 검색기별 순위, 근거 선택, 그래프 후보·선택 엣지, 프롬프트, 소요 시간)를 돌려준다. `get_debug_service()`는 `GRAPH_ON`과 관계없이 `graph.json`이 있으면 그래프를 붙여 두고 요청마다 켜고 끈다. 단계를 추가하면 `prepare()`의 `trace` 기록과 화면도 함께 고칠 것.
- `found=false`면 '찾을 수 없음' 박스로 표시한다. 마크다운은 `app.js`의 `renderMarkdown`이 번호/글머리 목록·굵게·`※` 주의 문구만 처리한다.

### 색인 경로 (`app/ingest/pipeline.py`)

`Data/raw/*.pdf` → `loader.py`(PyMuPDF 블록 추출, 인쇄 쪽번호·캡션 감지) → `cleaner.py`(반복 머리글 통계 감지, 한글 줄바꿈 복원) → `chunker.py` → 임베딩 → Qdrant 컬렉션 재생성 + BM25 pickle + `chunks.jsonl`.

`chunker.py`가 가장 까다로운 부분이다. 번호 제목(`2.3.4.3`) 기준으로 섹션을 나누되:
- `SectionTracker.accept`가 번호 역행·장 건너뜀을 걸러 본문 속 숫자(`5.0 이상`)나 목차 반복을 제목으로 오인하지 않게 한다.
- 항목 기호로 시작하지 않고 앞 문단이 `.`/`:`로 안 끝나면 이어지는 줄로 보고 합친다(들여쓰기 줄이 별도 블록으로 떨어지는 PDF 특성).
- `section_path`에 기관명이 있으면 `org` 메타데이터로 뽑는다.
- 긴 섹션은 문단 경계에서 1000자 이하로 나누고 마지막 문단을 겹친다.

청킹을 손대면 `--dry-run`으로 `Data/using/chunks.jsonl`을 검수하고, 재색인 후 `scripts/eval.py`로 검색 지표를 이전 기준선과 비교한다.

## 설정

모든 설정은 `.env`(`.env.example` 참고) → `app/config.py`의 pydantic `Settings`. 서비스 주소는 `localhost`가 아니라 `127.0.0.1`로 둔다(Windows에서 연결마다 IPv6 시도로 약 2초 지연 — 답변 5초→2초 차이). 경로 기본값은 프로젝트 루트 기준이며 `get_settings()`는 `lru_cache`라 테스트에서 바꾸려면 캐시를 지워야 한다.

## 생성물 (git 미추적)

`Data/using/`(chunks.jsonl, bm25.pkl, figures/)과 `eval/results/`는 스크립트가 재생성한다.

## 평가 데이터 형식

- `eval/qa_golden.jsonl`: `{id, question, gold: [섹션번호], keywords}` — `gold`가 빈 배열이면 문서 밖 질문(거절해야 정답).
- `eval/qa_colloquial.jsonl`: `{id, split, type: colloquial|followup|switch|oos, history: [앞 질문], question, gold}` — 검색 평가는 앞 대화 답변을 생략하고, `--generate`는 앞 대화도 실제로 답하게 한다.
- `eval/qa_confusion.jsonl`: `{id, split: dev|holdout, question, gold, must, forbid, note}` — `must` 포함(`"바깥|밖"`처럼 `|`로 동의어 허용) + `forbid` 미포함 + 인용 섹션이 모두 `gold` 안일 때만 통과.
