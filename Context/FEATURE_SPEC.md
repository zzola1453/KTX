# 기능 명세서 — 코레일챗 (ko-chat)

> 기준: `kkh` 브랜치 658b716 · 작성일 2026-11-02
> 구조·모듈 설명은 [`ARCHITECTURE.md`](ARCHITECTURE.md), 인터페이스 계약 원본은 [`feature_contract.md`](feature_contract.md).

## 1. 개요

| 항목 | 내용 |
|---|---|
| 목적 | 설비 긴급 보수·유지관리 현장에서 사내 매뉴얼 근거를 인용한 조치 답변·보고서·견적 검토 제공 |
| 사용자 | 코레일 현장 정비·운전 직원(채팅·보고서·훈련), 관리자(통계·자료 검수), 계약 담당(견적 검토) |
| 배포 | 내부망 Windows 서버 1대 (`scripts/start.ps1`, `0.0.0.0:8000`). 외부 LLM API·외부 CDN 사용 안 함 |
| LLM | 로컬 Ollama (`qwen2.5:7b`/`14b`), 임베딩 `bge-m3`. **모델 학습 없음** — 자료는 색인만 |
| 데이터 | 현재 임시: `Data/raw/비상시조치.pdf` + 가상 자료 `Data/raw/synthetic/`. 실데이터 수령 시 교체 후 재색인 |

## 2. 기능 목록

| ID | 기능 | 화면 | API | 담당 모듈 |
|---|---|---|---|---|
| F-1 | 매뉴얼 질의응답 (RAG + 인용) | `/` | `POST /chat`, `POST /chat/stream` | `generation/chat.py` |
| F-2 | 질문 분기 (인사·되묻기·에러코드·보고서) | `/` | 〃 | `retrieval/router.py` |
| F-3 | 고장코드 즉답 | `/` | 〃 | `chat.error_code_answer` |
| F-4 | 보고서 작성 (F01~F05, F00) | `/` | 〃 + `GET /reports/{id}/{md\|docx}` | `generation/report.py` |
| F-5 | 교대 인수인계서 | `/` 사이드바 | `POST /handover` | `report.save_handover` |
| F-6 | 안전 경고·유사 고장 사례 | `/` | 응답 `warnings`, `cases` | `services/safety.py`, `search_cases` |
| F-7 | 현장 사진 질의 | `/` | `ChatRequest.image` | `services/media.py` (VLM) |
| F-8 | 음성 입력·읽어주기 | `/` | `POST /stt` | `services/media.py` (faster-whisper) |
| F-9 | 용어 툴팁 | `/` | `GET /glossary` | `HybridRetriever.glossary` |
| F-10 | 피드백 (👍/👎) | `/` | `POST /feedback` | `services/logs.py` |
| F-11 | 자료실 (열람·검수·업로드) | `/library` | `/library/tree`, `/library/review`, `/library/upload` | `services/library.py`, `pipeline.add_file` |
| F-12 | 비상 조치 훈련 (채점) | `/training` | `/training/scenarios`, `/training/grade` | `services/training.py` |
| F-13 | 견적 검토 + 실정보고서 | `/estimate` | `/estimate/review`, `/estimate/trends` | `services/estimate.py` |
| F-14 | 관리자 통계·감사 로그 | `/admin` | `GET /admin/stats` | `services/logs.py` |
| F-15 | 색인 (전체·단일 파일) | — (CLI) | `POST /ingest` (localhost만) | `ingest/pipeline.py` |
| F-16 | 상태 점검 | 화면 상단 상태 표시 | `GET /health` | `main.health` |

## 3. 기능 상세

### F-1 매뉴얼 질의응답

- **입력**: `ChatRequest { question(1~2000자), session_id?, top_k?(1~20), org?, image?, user?, form? }`
- **처리**: 라우팅 → (후속 질문이면 직전 질문 결합) → 하이브리드 검색(dense + BM25 → RRF) → LLM 근거 선택(최대 3개) → 프롬프트(시스템 + 최근 4턴 + `<근거>`) → 생성
- **출력**: `ChatResponse { answer, found, sources[], session_id, route, model, file?, warnings[], cases[] }`
- **스트리밍**: SSE `meta`(session_id, route, model) → `token`* → `sources`(found, sources, file, warnings, cases)
- **규칙**
  - 답변의 `[n]` 인용을 파싱해 **실제 인용된 근거만** `sources`로 반환. `[1-2]` 범위, `[1, 2]` 나열 인식. `[6.3.3]`·`[근거 1]` 같은 잘못된 형식은 `[n]`으로 교정.
  - 근거가 없으면 `NOT_FOUND` 문구로 시작 → `found=false`, 화면은 '찾을 수 없음' 박스.
  - 근거를 골랐는데 NOT_FOUND로 답하면 1회 재질의(7b 보정).
  - 질문에 기관명이 하나 있으면 다른 기관 섹션을 순위에서 뒤로 민다.
  - 세션은 sqlite에 최근 4턴 보관(최대 1000세션 LRU). 서버 재시작 후에도 유지.
- **출처 카드**: 섹션 번호·제목·경로·쪽, 원문 링크(`/files/…#page=N` / 자료실 섹션 앵커 / 표 행 앵커), 그림 썸네일, 개정일 배지.
- **화면 부가**: 번호 단계 답변 → 체크박스, "조치 보고서 만들기" 버튼(체크 단계를 '조치 완료'로 붙여 보고서 요청), 답변 소요 시간 표시.

### F-2 질문 분기 (`route.kind`)

| kind | 조건 | 동작 |
|---|---|---|
| `report` | 문서 어휘 + 요청형 어미("…보고서 작성해줘") | F-4 |
| `error_code` | 고장코드 정규식 일치(`PT-101`, 띄어 쓴 `PT 101`은 표에 있을 때만) | F-3 |
| `meta` | 인사·감사·챗봇 자체 질문 | 검색·LLM 없이 고정 답변 |
| `clarify` | 일반어(설비·고장)만 있고 구체 설비 어휘 없음 | 되묻기, 세션에 남겨 다음 답과 결합 |
| `manual` | 그 외 | F-1 기본 경로 |

### F-3 고장코드 즉답

- 질문의 코드가 `error_codes.csv`에 있으면 **LLM 없이** 표 행(증상·원인·조치) + `manual_ref` 섹션 원문으로 답한다.
- 표에 없는 코드는 "등록되지 않은 코드" 안내.

### F-4 보고서 작성

| 양식 | 트리거 어휘 |
|---|---|
| F01 장애보고서 | 기본값 |
| F02 사고경위서 | 경위서 |
| F03 일일점검일지 | 점검일지, 일일점검 |
| F04 선로작업계획서 | 작업계획 |
| F05 교대인수인계서 | 인수인계 |
| F00 검토보고서 | 사고 어휘 없이 요약·검토·분석·비교 요청 (업로드 문서용) |
| F06 실정보고서 | 견적 검토 결과에서만 (F-13) |

- 요청 표현을 뺀 진술을 LLM이 매뉴얼 용어 검색어로 변환해 검색. 기관 미지정 시 한국철도공사 우선.
- LLM은 제목·발생 개요·조치 현황만 작성(사용자가 말한 사실만, 안 한 조치는 "확인 필요"). '매뉴얼상 조치 기준'은 근거 원문을 그대로 첨부.
- `app/templates/report_template.docx`(공문서 양식: 결재란·문서번호·보고일시)를 채워 `.docx` + 미리보기용 `.md` 생성, 7일 보관.
- 응답 `file: {id, title}` → 파일 카드(미리보기·Word·.md 다운로드).

### F-5 교대 인수인계서

- 사이드바에서 최근 대화 선택 → `HandoverRequest { items[1~50], from_user, to_user, note }` → LLM 요약 → F05 양식 파일.

### F-6 안전 경고·유사 사례

- `warnings`: 고위험 작업 어휘(전차선·단전·접지·선로 출입·고압·구원연결 등) 경고 + 근거 부족 시 "관제·상급자 확인 후 조치".
- `cases`: 고장 이력(`failure_history.csv`, 작성된 보고서) 중 질문과 관련된 상위 사례 카드.

### F-7 / F-8 사진·음성

- 사진: data URL(긴 변 1280px 축소) → VLM(`qwen2.5vl:7b`)이 한 문장 설명 → 검색어에 결합. 모델 없으면 경고만 붙이고 글로 진행.
- 음성 입력: MediaRecorder → `/stt`(faster-whisper). 미설치(501)면 브라우저 Web Speech API, 둘 다 없으면 버튼 숨김. 읽어주기는 `speechSynthesis`.

### F-9 / F-10 용어·피드백

- 용어집 단어가 답변에 처음 나오면 점선 밑줄 + 툴팁.
- 👍/👎 + 의견 → `Data/using/feedback.jsonl`.

### F-11 자료실

- 왼쪽 트리(매뉴얼/표/양식/그림/시나리오/견적/업로드), 오른쪽 뷰어(md 렌더, csv 표, docx는 .md 미리보기 + 다운로드, 이미지). `#s-2.1`, `#r-12` 앵커로 스크롤·강조.
- 파일·섹션별 검수(맞음/틀림/메모) → `Data/review/review.json`(git 추적).
- **업로드**: `.pdf .md .txt .docx .csv .xlsx`, 50MB 이하 → `Data/raw/uploads/` 저장 후 **그 파일만** 색인에 추가. 삭제는 `uploads/` 아래만 허용.
- 일반 문서 처리: 표(CSV·XLSX)는 첫 열이 같은 행끼리 한 청크, docx·txt는 번호 제목 기준(없으면 1000자씩).

### F-12 훈련

- 시나리오(`training/scenarios.jsonl`) 목록(정답 제외) → 사용자 답안 → 키워드 + LLM 인용으로 단계별 일치 판정, 순서 역전 감점(30점) → `GradeResponse { score, matched, missed, feedback, expected_steps, manual_ref, url }`.

### F-13 견적 검토

- **입력**: 업체 견적서(xlsx/csv), 품셈 분야(철도·궤도 / 건축), 업체명, 허용 오차(기본 10%), 제목.
- **기준 자료**: `pumsem_<연도>.csv`(공종별 노무·재료·경비 품) + `wages_<연도>.csv` + `materials_<연도>.csv`. 최신 연도 자동 선택, 재색인 불필요.
- **처리**: 머리글 자동 인식 → 항목명 ↔ 품셈 공종 매칭(문자 bigram 후보 → 애매하면 LLM이 후보 중 선택, 이전 매칭 기억) → **금액은 코드가 계산**(공구손료 = 노무비 3%) → 1식 항목은 규격의 수량(L=…m 등)으로 분해 → 차이율로 적정/과다/과소 판정.
- **출력**: 선택한 품셈 분야 기준 항목별 비교표, 분야별 업체·공종 경향(`/estimate/trends?catalog=`), F06 실정보고서 파일. 결과 `Data/using/estimates/<id>.json`, 이력 `history.jsonl`.
- **기준 자료 격리**: 철도는 `Data/raw/pumsem/rail/`을 사용한다. 현재 `Data/raw/pumsem/building/`에는 예시 견적 매칭용 가상 품셈·노임·자재 단가가 있으며 결과에 가상 기준으로 표시한다. 실제 공사비 검토에 적용하기 전 검증된 공식 기준자료로 세 CSV를 교체해야 한다. 기준의 출처 필드에 `가상`이 있으면 결과에도 가상 기준으로 표시한다.

### F-14 관리자 통계

- 전체 질문 수, 일별·경로별·문서별 분포, 상위 질문, 찾지 못한 질문, 피드백 요약. 원천은 감사 로그 `Data/using/audit.jsonl`(ts, user, session_id, question, route, found, chunk_ids, elapsed_ms).
- 인증 없음(사내망 MVP).

### F-15 색인

- 전체: `python scripts/ingest.py` 또는 `POST /ingest`(서버 PC localhost만 — 재색인 중 전체 검색 중단).
- 단일 파일: 자료실 업로드 시 `pipeline.add_file`(전역 락으로 동시 색인 1개).
- 재색인 시 섹션 본문 해시를 비교해 바뀐 섹션에 `updated` 날짜 기록, 변경 목록 `Data/using/changes.json`.

## 4. 비기능 요구사항

| 항목 | 기준 / 현황 |
|---|---|
| 보안 | 외부 API·CDN 없음, 자료 외부 반출 없음. Qdrant는 127.0.0.1에만 노출. `/ingest` localhost 제한, 업로드 삭제는 `uploads/`만 |
| 성능 | 8GB GPU + 7b: 답변 중앙 약 2초. 서비스 주소는 `127.0.0.1`(IPv6 시도 지연 회피), `KEEP_ALIVE=24h` + 시작 시 warm-up |
| 정확도 (PDF 50문항) | hybrid Hit@1 0.867, 문서 밖 질문 거절 1.00, 표시 출처 전부 정확 0.956 |
| 정확도 (가상 자료) | hybrid Hit@1 0.968, 키워드 재현율 0.893 |
| 섹션 혼동 | 근거 선택 적용 0.64 → 0.93 (PDF 기준), 가상 자료 혼재 시 0.786 |
| 이식성 | 도메인 비종속 — `Data/raw` 교체 + 재색인만으로 다른 매뉴얼 적용 |
| 모바일 | 360px 폭에서 레이아웃 유지 |
| 보관 | 보고서 7일, 세션 최대 1000개 |

## 5. 알려진 제약

- 7b 모델의 섹션 혼동 오답 일부 남음(16GB GPU + 14b 권장).
- 되묻기·기관 구분 어휘는 수작업 목록 — 실매뉴얼 수령 후 섹션 제목에서 보강 필요.
- 사용자 인증·권한 없음(통계·검수 모두 공개).
- 다중 턴 평가셋 없음.
