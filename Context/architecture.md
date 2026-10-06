# 현재 시스템 구조

- 기준: `graph-rag` 브랜치 (2026-10-05)
- 한 줄 요약: 하이브리드 검색(dense + BM25) 앞뒤에 로컬 LLM 판단 단계 2~3개를 붙인 **고정 순서 RAG 파이프라인**이다. 에이전트처럼 스스로 다음 행동을 고르는 반복 구조는 아니다.
- 프레임워크: 없음. LangChain·LangGraph 미사용, Ollama·Qdrant 클라이언트를 직접 호출한다.

## 1. 구성 요소

| 역할 | 사용 기술 | 위치 | 비고 |
|---|---|---|---|
| LLM | Ollama `qwen2.5:14b` (8GB GPU는 `qwen2.5:7b`) | `app/generation/llm.py` | temperature 0.1, num_ctx 8192, keep_alive 24h. JSON 스키마(`format`)로 구조화 출력 |
| 임베딩 | Ollama `bge-m3` (1024차원) | `app/retrieval/embedder.py` | `EMBED_ON_CPU=true`면 CPU |
| 벡터 DB | Qdrant (Docker, :6333) | `app/retrieval/vector_store.py` | 컬렉션 `manuals`, cosine. `org`·`doc_type`·`section_no` 등 payload 인덱스 |
| 키워드 검색 | BM25 (`rank_bm25`) + kiwipiepy 형태소 | `app/retrieval/bm25.py` | 체언·용언 어간·숫자·코드만 토큰화. 질의만 동의어 확장 |
| 재순위화 (선택) | `BAAI/bge-reranker-v2-m3` | `app/retrieval/reranker.py` | 기본 꺼짐, 평가에서도 미사용 |
| 참조 그래프 (실험) | `Data/using/graph.json` | `app/graph/` | 기본 꺼짐 (`GRAPH_ON=false`) |
| API·UI | FastAPI + 순수 HTML/JS | `app/main.py`, `app/static/` | SSE 스트리밍, 외부 CDN 없음 |
| 세션 | 인메모리 | `app/generation/chat.py` `SessionStore` | 최근 4턴, 최대 1000세션 LRU, 재시작 시 소멸 |

모든 부품은 `app/deps.py`의 `build_service()`에서 조립된다. API, CLI(`scripts/ask.py`), 평가 스크립트가 같은 조립 함수를 쓴다.

## 2. 질의 경로

진입점은 `ChatService.prepare()` (`app/generation/chat.py`)이다.

```mermaid
flowchart TD
    Q[질문 + 세션 이력] --> R{route<br/>정규식}
    R -- meta 인사·챗봇 질문 --> M[고정 답변<br/>검색·LLM 없음]
    R -- clarify 설비 불명 --> C[되묻기 답변<br/>세션에 남김]
    R -- manual / error_code --> W[① 질의 재작성<br/>LLM]
    W --> S[② 하이브리드 검색<br/>원래 질문 + 재작성 질의<br/>dense + BM25 → RRF]
    S --> E[③ 근거 선택<br/>LLM, 최대 3개]
    E --> G{GRAPH_ON?}
    G -- 예 --> X[④ 그래프 확장<br/>LLM, 엣지 최대 2개]
    G -- 아니오 --> P
    X --> P[프롬프트 조립<br/>SYSTEM + 최근 4턴 + 근거]
    P --> A[⑤ 답변 생성<br/>LLM 스트리밍]
    A --> F[인용 파싱<br/>sources·found 결정]
```

질문 하나에 들어가는 LLM 호출은 **3회**(재작성, 근거 선택, 답변)이고, 그래프를 켜고 따라갈 엣지가 있으면 **4회**다. LLM 판단 단계는 모두 실패하면 원래 입력을 그대로 넘긴다(fail-open).

### 단계별 상세

| 단계 | 파일 | 하는 일 | LLM | 끄는 설정 | 실패 시 |
|---|---|---|---|---|---|
| 라우팅 | `app/retrieval/router.py` | 에러코드 정규식 감지, 인사·챗봇 질문(meta), 설비 불명 질문(clarify) 분기. 질문 속 기관명으로 `org_hint` 설정 | 없음 | — | — |
| ① 질의 재작성 | `app/generation/rewriter.py` | 구어체에서 핵심만 뽑아 매뉴얼 용어로 바꾸고(섹션 제목 목록을 프롬프트에 넣음), 후속 질문인지 판정. 후속이면 직전 사용자 질문을 붙임 | JSON `{query, keywords, followup}` | `REWRITE_ON`, `REWRITE_VOCAB` | 정규식 휴리스틱(`FOLLOWUP_RE`/`DOMAIN_RE`) |
| ② 하이브리드 검색 | `app/retrieval/hybrid.py` | 질의마다 dense 20개 + BM25 20개를 RRF(k=60)로 합침. 원래 질문과 재작성 질의를 다시 RRF(원래 질문 가중치 0.7). 지목하지 않은 기관 섹션은 뒤로 밂(`prefer_org`). 상위 5개 | 없음 | `RERANK_ON`으로 재순위화 추가 | — |
| ③ 근거 선택 | `app/generation/selector.py` | 후보 5개 중 상황·기관·주체가 맞는 것만 최대 3개 고름. 같은 섹션의 다른 청크는 함께 넘김 | JSON `{ids}` | `SELECT_ON` (운영·평가에서는 항상 켬) | 원래 후보 전부 |
| ④ 그래프 확장 (실험) | `app/graph/expander.py` | 고른 근거에서 나가는 "이름만 부름 → 설명 섹션" 엣지를 후보로 나열하고 필요한 것만 골라 근거 뒤에 덧붙임 | JSON `{ids}` | `GRAPH_ON` (기본 false) | 원래 근거 |
| ⑤ 답변 생성 | `app/generation/prompts.py`, `llm.py` | 근거만 써서 단계별로 답하고 문장마다 `[n]` 인용. 못 찾으면 `NOT_FOUND` 문구로 시작 | 스트리밍 | — | — |
| 인용 파싱 | `app/generation/chat.py` | `[1]`, `[1-2]`, `[1, 2]`를 파싱해 실제 인용된 근거만 `sources`로. `NOT_FOUND`로 시작하면 `found=false` | 없음 | — | 인용 표기가 없으면 근거 전체 |

후속 질문이면 근거 선택과 답변 프롬프트의 질문 칸에 `(앞 질문: …)`을 함께 적는다. 7b 모델이 대화 이력만으로는 "그럼 서울교통공사는?"을 잇지 못했기 때문이다.

## 3. 색인 경로

진입점은 `python scripts/ingest.py` 또는 `POST /ingest`(localhost만)이고, 처리는 `app/ingest/pipeline.py`가 한다.

```
Data/raw/*.pdf
  → loader.py    PyMuPDF 블록 추출, 인쇄 쪽번호·그림 캡션 감지
  → cleaner.py   반복 머리글 제거, 한글 줄바꿈 복원
  → chunker.py   번호 제목(2.3.4.3) 기준 섹션 분할, 1000자 이하로 나누고 마지막 문단 겹침, section_path에서 org 추출
  → 임베딩(bge-m3) → Qdrant 컬렉션 재생성
  → BM25 인덱스 → Data/using/bm25.pkl
  → Data/using/chunks.jsonl
```

그래프는 따로 만든다: `python scripts/build_graph.py` → `Data/using/graph.json`. 재색인 뒤에는 이 스크립트를 다시 돌려야 한다(`/ingest`와 연결돼 있지 않음).

| 생성물 | 내용 | 현재 수치 |
|---|---|---|
| `chunks.jsonl` | 청크 원문 + 메타데이터(섹션 번호·경로·쪽·기관) | 157개 |
| `bm25.pkl` | BM25 인덱스 | — |
| `graph.json` | 설명 청크 → 개념(`defines`), 부르는 청크 → 설명 청크(`links`) | 설명 청크 102개, 엣지 195개 |
| Qdrant `manuals` | 청크 벡터 | 157개 |

에러코드 표(CSV/XLSX)는 스키마·라우팅·필터만 준비돼 있고 `load_error_code_table`이 미구현이라 건너뛴다.

## 4. API 계약

| 경로 | 설명 |
|---|---|
| `GET /` | 채팅 UI |
| `POST /chat` | `{question, session_id?, top_k?, org?}` → `{answer, found, sources[], session_id, route, model}` |
| `POST /chat/stream` | SSE: `meta`(session_id, route, model) → `token` 여러 번 → `sources`(found, sources) |
| `POST /ingest` | 재색인. 서버 PC(localhost)에서만 허용 |
| `GET /health` | Qdrant·Ollama 상태, 색인 청크 수, 모델 준비 여부 |
| `/files/<원본>#page=N` | 출처 카드에서 원문 PDF 쪽 열기 |

`prompts.py`의 규칙 2(NOT_FOUND 문구)와 규칙 4(`[n]` 인용)는 `found`·`sources` 판정과 평가 지표가 기대는 계약이다. 바꾸면 `chat.cite_numbers`, `app.js`의 `citeNums`, 평가 스크립트를 함께 고쳐야 한다.

## 5. 각 단계의 효과 (평가 수치)

| 단계 | 평가 | 끔 → 켬 | 모델 |
|---|---|---|---|
| 근거 선택 | 섹션 혼동 통과율 | 0.64 → 0.93 | qwen2.5:14b |
| 질의 재작성 | 구어체 검색 Hit@5 | 0.60 → 0.88 | qwen2.5:14b |
| 질의 재작성 | 구어체 생성 통과율 | 0.56 → 0.76 | qwen2.5:14b |
| 질의 재작성 (부작용) | 정돈된 질문 citation_precise | 0.933 → 0.889 | qwen2.5:14b |
| 그래프 확장 | 여러 섹션 질문 통과율 (18문항, 1회) | 0.389 → 0.611 | qwen2.5:14b |
| 그래프 확장 (부작용) | 섹션 혼동 통과율 (14문항 × 2회) | 0.857 → 0.786 | qwen2.5:14b |

지연은 질문당 약 2.5~4초다(RTX 4080 SUPER 16GB 기준, 재작성이 약 +1초). 측정 조건과 원본 결과는 `Context/MVP_performance.md`, `Context/graph_rag_experiment.md`, `eval/results/`에 있다.

## 6. 설정 (`.env` → `app/config.py`)

| 설정 | 기본값 | 설명 |
|---|---|---|
| `LLM_MODEL` | `qwen2.5:14b` | 8GB GPU는 `qwen2.5:7b` |
| `EMBED_MODEL` | `bge-m3` | |
| `EMBED_ON_CPU` | false | 8GB GPU면 true (LLM과 GPU를 다투지 않게) |
| `KEEP_ALIVE` | 24h | 서버 시작 시 `_warm_up`이 모델을 미리 올림 |
| `RETRIEVE_TOP_K` / `FINAL_TOP_K` | 20 / 5 | 검색기별 후보 수 / 근거 선택에 넘기는 수 |
| `RRF_K` | 60 | |
| `RERANK_ON` | false | |
| `SELECT_ON` | true | 모델 비교 평가도 항상 켠 상태로 |
| `REWRITE_ON` / `REWRITE_VOCAB` | true / true | |
| `REWRITE_ORIG_WEIGHT` | 0.7 | 원래 질문 검색 결과의 RRF 가중치 |
| `GRAPH_ON` | false | `graph.json` 필요. `.env.example`에는 아직 없음 |

서비스 주소는 `localhost`가 아니라 `127.0.0.1`로 둔다(Windows에서 연결마다 약 2초 지연).

## 7. 구조상 한계

- **한 번 돌면 끝난다.** 근거가 부족해도 다시 검색하지 않는다. 첫 검색이 틀리면 근거 선택·그래프 확장도 소용없다(여러 섹션 질문 m04, m06, m07).
- **판단이 단계마다 흩어져 있다.** 재작성·선택·확장이 각자 LLM을 부르지만, "답하기에 충분한가"를 보는 단계는 없다.
- **그래프는 1단계, 엣지 한 종류**(부름 → 설명)뿐이고, 글자가 일치해야만 이어진다.
- **세션이 인메모리**라 재시작하면 맥락이 사라진다.
- **에러코드 경로는 스텁**이다.
- **추론 과정이 UI에 드러나지 않는다.** 어떤 질의로 검색했는지, 어떤 근거를 버렸는지, 어떤 엣지를 따라갔는지 보이지 않는다(`GraphExpander.last`, 각 단계의 `stats`에만 남음).
