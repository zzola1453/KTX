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

진입점은 `ChatService.prepare()` (`app/generation/chat.py`)이다. `/chat`은 `answer()`, `/chat/stream`은 `stream()`, `/debug/trace`는 `trace()`를 거치지만 셋 다 `prepare()`로 근거와 프롬프트를 만든다. 아래 그림의 숫자·조건은 코드 기본값 기준이다.

### 2.1 전체 흐름

굵은 테두리(`LLM`)는 Ollama LLM을 부르는 단계, 점선은 실패하거나 꺼졌을 때 가는 길이다.

```mermaid
flowchart TD
    IN(["질문 + session_id + org 필터(선택)"]) --> HIST["세션 이력 불러오기<br/>SessionStore: 최근 4턴 = 메시지 8개"]
    HIST --> R1

    subgraph ROUTE["라우팅 · router.py · 정규식만 사용"]
        R1{"에러코드 패턴?<br/>CH05, E-12, '에러 05' 등<br/>숫자 포함, KTX·PSD 등 제외"}
        R1 -- 예 --> RE["kind = error_code<br/>dense 가중치 0.7 · BM25 1.5<br/>org 필터만 적용<br/>(doc_type 필터는 에러코드 문서가 생기면)"]
        R1 -- 아니오 --> R2{"meta?<br/>설비 어휘 없음 그리고<br/>인사·감사만 있음 / '뭘 물어봐' /<br/>챗봇 주어 + 정체·기능 질문"}
        R2 -- 아니오 --> R3{"clarify?<br/>설비·고장 같은 일반어만 있고<br/>구체 설비·상황 어휘 없음"}
        R3 -- 아니오 --> RM["kind = manual<br/>dense 1.0 · BM25 1.0<br/>질문에 기관명이 하나만 있으면 org_hint"]
    end

    R2 -- 예 --> META["meta_answer(): 고정 답변<br/>인사 · 감사 · 자기소개 중 하나<br/>검색·LLM 없음, 세션에 남기지 않음"]
    R3 -- 예 --> CLAR["CLARIFY_ANSWER로 되묻기<br/>세션에 남김 → 다음 입력이 원래 질문과 이어짐"]
    META --> OUT_META(["응답: sources 없음"])
    CLAR --> OUT_META

    RE --> W0
    RM --> W0

    subgraph REWRITE["① 질의 재작성 · rewriter.py"]
        W0{"REWRITE_ON?"}
        W0 -- 예 --> W1[["LLM · JSON 스키마<br/>입력: 시스템 프롬프트 + 매뉴얼 섹션 제목 목록(REWRITE_VOCAB)<br/>+ 앞 사용자 질문 최대 2개 + 이번 질문<br/>출력: {query, keywords ≤6, followup}"]]
        W1 -- 성공 --> W2["검색 질문 sq = 앞 질문 + 이번 질문<br/>(앞 질문이 있고 followup 또는 직전 답이 되묻기일 때)<br/>아니면 sq = 이번 질문<br/>질의 2개 = [sq, query + query에 없는 keywords]"]
        W0 -. 아니오 .-> WH
        W1 -. JSON 실패·빈 query .-> WH["정규식 휴리스틱<br/>앞 질문이 있고 (직전 답이 되묻기 / '그럼·그리고…'로 시작 /<br/>설비 어휘 없음)이면 sq = 앞 질문 + 이번 질문<br/>질의 1개 = [sq]"]
    end

    W2 --> S2
    WH --> S1

    subgraph SEARCH["② 하이브리드 검색 · hybrid.py (세부는 2.2)"]
        S1["retrieve(sq, top_k=5)"]
        S2["retrieve_many: 질의마다 retrieve(q, top_k=20)<br/>→ 질의 간 RRF(k=60), 가중치 [원래 0.7, 재작성 1.0]<br/>→ org_hint가 있으면 prefer_org → 상위 5개"]
    end

    S1 --> ASK
    S2 --> ASK
    ASK["LLM에 보여 줄 질문 asked<br/>sq가 이번 질문과 같으면 그대로,<br/>다르면 '이번 질문 (앞 질문: …)'"] --> E0

    subgraph SELECT["③ 근거 선택 · selector.py"]
        E0{"SELECT_ON 그리고 후보 2개 이상?"}
        E0 -- 예 --> E1[["LLM · JSON {ids}<br/>후보마다 섹션 경로 · 기관 · 본문 앞 220자<br/>규칙: 상황·주체·기관이 정확히 맞는 것만, 최대 3개"]]
        E1 -- 성공 --> E2["유효한 번호만 순서대로 채택(중복 제거)<br/>+ 같은 섹션의 다른 청크를 함께 붙임<br/>→ 최대 4개"]
        E1 -. JSON 실패 / 빈 선택 .-> E3["후보 5개 그대로 통과 (fail-open)"]
        E0 -. 아니오 .-> E3
    end

    E2 --> G0
    E3 --> G0

    subgraph GRAPH["④ 그래프 확장 · expander.py (실험)"]
        G0{"GRAPH_ON + graph.json 있음?<br/>(/debug는 요청마다 켜고 끔)"}
        G0 -- 예 --> G1["후보 엣지 모으기<br/>근거 청크마다 graph.out_links<br/>설명 섹션이 이미 근거에 있으면 제외<br/>(설명 청크, 개념) 중복 제거"]
        G1 --> G2{"후보 있음?"}
        G2 -- 예 --> G3[["LLM · JSON {ids}<br/>후보마다 개념 이름 + 근거 본문에서 그 이름이 나온 줄(120자)<br/>+ 설명 섹션 경로<br/>규칙: 질문이 그 항목의 방법·구성·기준까지 물을 때만, 최대 2개"]]
        G3 -- 성공 --> G4["고른 설명 청크를 근거 뒤에 덧붙임 (최대 2개)<br/>notes: '[n]의 &quot;개념&quot; 설명'"]
        G3 -. JSON 실패 .-> G5["근거 그대로 (fail-open)"]
        G2 -. 아니오 · LLM 안 부름 .-> G5
        G0 -. 아니오 .-> G5
    end

    G4 --> P
    G5 --> P

    subgraph GEN["⑤ 답변 생성 · prompts.py, llm.py"]
        P["메시지 조립<br/>system: SYSTEM_PROMPT (규칙 7개)<br/>+ 세션 이력 최대 8개 메시지<br/>+ user: &lt;근거&gt; [n] 섹션 경로 (p.쪽, 기관) — notes / 본문 &lt;/근거&gt; 질문: asked"]
        P --> L[["LLM · temperature 0.1 · num_ctx 8192<br/>/chat: chat() 한 번에 / /chat/stream: stream() 토큰 단위"]]
        L --> SAVE["세션에 (질문, 답변) 저장"]
    end

    SAVE --> POST

    subgraph POSTP["후처리 · chat.py"]
        POST{"답변이 NOT_FOUND 문구로 시작?"}
        POST -- 예 --> NF["found = false, sources = []"]
        POST -- 아니오 --> CI["[1] · [1-2] · [1, 2] 형식 파싱<br/>인용된 번호의 근거만 sources<br/>인용 표기가 하나도 없으면 근거 전체"]
        CI --> SRC["Source.ref = 근거 안 위치(= 답변의 [n])<br/>섹션 · 쪽 · 기관 · 본문 앞 200자"]
    end

    NF --> OUT(["응답: answer, found, sources, session_id, route, model"])
    SRC --> OUT

    classDef llm stroke-width:3px
    class W1,E1,G3,L llm
```

### 2.2 검색 한 번(`retrieve`)의 내부

`retrieve_many`는 질의마다 이 과정을 돈 뒤(`top_k=20`) 결과를 한 번 더 RRF로 합친다. 그래서 `prefer_org`와 재순위화도 질의마다 한 번, 합친 뒤 한 번(`prefer_org`만) 적용된다.

```mermaid
flowchart LR
    Q(["질의 문자열 q<br/>Route: 가중치 · conditions · org_hint"]) --> D1
    Q --> B1

    subgraph DENSE["Dense"]
        D1["Ollama bge-m3 임베딩<br/>(EMBED_ON_CPU면 CPU)"] --> D2["Qdrant query_points<br/>cosine · limit 20<br/>conditions가 있으면 payload 필터(org 등)"]
    end

    subgraph SPARSE["BM25"]
        B1["kiwipiepy 형태소 분석<br/>체언·용언 어간·외국어·숫자만<br/>+ 에러코드·절 번호 통째 토큰"] --> B2["Data/synonyms.json으로 질의 토큰만 확장<br/>(색인 토큰은 그대로)"]
        B2 --> B3["BM25Okapi 점수 > 0 인 청크<br/>conditions 불일치는 건너뜀 · 최대 20개"]
    end

    D2 --> F["RRF 결합 (k=60)<br/>점수 = Σ 가중치 / (60 + 순위)<br/>manual: dense 1.0 · BM25 1.0<br/>error_code: dense 0.7 · BM25 1.5"]
    B3 --> F
    F --> RR{"RERANK_ON?"}
    RR -- 예 --> RK["bge-reranker-v2-m3 cross-encoder<br/>상위 20개 재정렬"]
    RR -- 아니오 --> PO
    RK --> PO{"org_hint 있음?"}
    PO -- 예 --> PF["prefer_org: 지목 기관·공통이 아닌 섹션만 뒤로<br/>(나머지 순서 유지, 지목 기관을 앞으로 끌지는 않음)"]
    PO -- 아니오 --> TOP
    PF --> TOP(["상위 top_k개"])
```

### 2.3 호출 순서 (`/chat/stream`, 재작성·근거 선택·그래프 모두 켠 경우)

```mermaid
sequenceDiagram
    autonumber
    participant B as 브라우저 (app.js)
    participant A as FastAPI (main.py)
    participant C as ChatService
    participant O as Ollama
    participant Q as Qdrant

    B->>A: POST /chat/stream {question, session_id}
    A->>C: stream() → prepare()
    C->>C: route() · 세션 이력 조회
    C->>O: LLM chat (재작성, JSON)
    O-->>C: {query, keywords, followup}
    loop 질의 2개 (원래 질문, 재작성)
        C->>O: embed (bge-m3)
        O-->>C: 벡터
        C->>Q: query_points (limit 20)
        Q-->>C: dense 후보
        C->>C: BM25 검색 (메모리) · RRF
    end
    C->>C: 질의 간 RRF · prefer_org · 상위 5개
    C->>O: LLM chat (근거 선택, JSON)
    O-->>C: {ids}
    opt 그래프 켬 + 후보 엣지 있음
        C->>O: LLM chat (엣지 선택, JSON)
        O-->>C: {ids}
    end
    C-->>A: session_id, route, 근거, 토큰 생성기
    A-->>B: event: meta {session_id, route, model}
    C->>O: LLM chat stream (답변)
    loop 토큰마다
        O-->>C: 토큰
        C-->>A: 토큰
        A-->>B: event: token
    end
    C->>C: 세션에 (질문, 답변) 저장
    A->>A: is_found · cited_hits · to_sources
    A-->>B: event: sources {found, sources}
```

질문 하나에 LLM 호출은 **3회**(재작성, 근거 선택, 답변)다. 그래프를 켜고 따라갈 엣지 후보가 있으면 **4회**, 검색 후보가 1개 이하면 근거 선택을 건너뛴다. 임베딩 호출은 질의 수만큼(보통 2회)이다. LLM 판단 단계(재작성·근거 선택·그래프)는 실패하면 원래 입력을 그대로 넘긴다(fail-open). 실패 횟수는 각 객체의 `stats`에만 남고 답변에는 드러나지 않는다.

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

```mermaid
flowchart TD
    RAW(["Data/raw/ 파일 (이름순)"]) --> T{"확장자"}
    T -- .pdf --> L["loader.py<br/>PyMuPDF 블록 추출<br/>인쇄 쪽번호(예: 2-15) · 그림 캡션 감지"]
    T -- .csv / .xlsx --> EC["error_codes.py<br/>load_error_code_table<br/>미구현: 경고 후 빈 목록"]
    L --> CL["cleaner.py<br/>여러 쪽에 반복되는 머리글 통계 감지·제거<br/>한글 줄바꿈 복원"]
    CL --> CH["chunker.py<br/>번호 제목(2.3.4.3)으로 섹션 분할<br/>SectionTracker가 번호 역행·장 건너뜀 제외<br/>항목 기호 없이 이어지는 줄은 앞 문단에 합침<br/>section_path에 기관명이 있으면 org<br/>1000자 초과 섹션은 문단 경계로 나누고 마지막 문단 겹침"]
    L -.->|"캡션 있는 쪽 (--no-figures가 아니면)"| FIG["extract_figures<br/>Data/using/figures/"]
    CH --> ALL["청크 목록"]
    EC --> ALL
    ALL --> J["Data/using/chunks.jsonl 저장"]
    J --> EMB["bge-m3 임베딩 (32개씩)<br/>입력: section_path + 본문"]
    EMB --> QD["Qdrant 컬렉션 삭제 후 재생성 (cosine)<br/>payload 인덱스: doc_id · doc_type · org · section_no · error_code · equipment<br/>→ upsert"]
    QD --> BM["BM25Okapi 색인 (형태소 토큰)<br/>Data/using/bm25.pkl"]
    BM --> RS["POST /ingest였다면 reset_service()<br/>다음 요청 때 BM25·서비스 다시 조립<br/>(세션 이력도 초기화)"]

    J -.->|"따로 실행: scripts/build_graph.py"| GX

    subgraph GB["그래프 생성 · app/graph/ (재색인과 연결 안 됨)"]
        GX{"graph_extract.jsonl에<br/>이미 추출한 청크? (--fresh면 무시)"}
        GX -- 아니오 --> EX[["LLM · JSON 스키마 (청크마다)<br/>defines: 이 섹션이 직접 설명하는 절차·설비·용어<br/>requires: 이름만 부른 것 (구분용, 그래프엔 안 씀)<br/>목록 최대 12개"]]
        EX --> CACHE["graph_extract.jsonl에 추가<br/>(중간에 멈춰도 이어서)"]
        GX -- 예 --> V
        CACHE --> V["defines 검증<br/>이름 4자 이상(띄어쓰기 제외)<br/>그리고 섹션 제목 또는 항목 머리에 실제로 나옴<br/>(뒤에 을·를·에·로… 가 붙으면 지시로 보고 제외)<br/>'… 시 X'는 조건 뗀 X(6자 이상)도 추가"]
        V --> TT["제목에 그 개념 이름이 들어간 다른 섹션도<br/>그 개념을 설명하는 청크로 추가"]
        TT --> LK["엣지 생성: 부르는 청크 → 설명 청크<br/>본문에 이름이 나옴(띄어쓰기·괄호 무시)<br/>같은 섹션 아님 · 기관 호환(같거나 한쪽이 공통)<br/>자기가 설명하는 개념 아님 · 20개 넘는 청크에 나오는 일반어 아님<br/>개념마다 설명 청크 최대 3개(같은 기관 먼저)"]
        LK --> GJ["Data/using/graph.json<br/>{links: [src, dst, concept], defines}"]
    end
```

그래프는 따로 만든다: `python scripts/build_graph.py` → `Data/using/graph.json`. 재색인 뒤에는 이 스크립트를 다시 돌려야 한다(`/ingest`와 연결돼 있지 않음). 추출 캐시(`graph_extract.jsonl`)는 청크 ID 기준이라, 청킹이 바뀌었으면 `--fresh`로 다시 뽑는다.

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
