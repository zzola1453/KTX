# 기능 확장 인터페이스 계약

> 병렬 작업(수집·검색 / 백엔드 / 화면)이 서로 맞물리도록 정한 규약. `app/schemas.py`가 기준이다.
> 후보 목록(A1~E4)은 대화에서 제안한 기능 번호.

## 파일 소유

| 트랙 | 파일 |
|---|---|
| 수집·검색 | `app/ingest/*`, `app/retrieval/{hybrid,vector_store,bm25}.py`, `scripts/ingest.py`, `tests/test_ingest*.py` |
| 백엔드 | `app/generation/*`, `app/main.py`, `app/deps.py`, `app/config.py`, `app/retrieval/router.py`, 새 모듈 `app/services/*`, `tests/test_api.py`, `tests/test_router.py`, `tests/test_services*.py` |
| 화면 | `app/static/*` (새 페이지 `library.html`, `admin.html`, `training.html` 포함) |
| 공통(변경 시 합의) | `app/schemas.py` |

## 데이터 규약 (수집·검색 트랙이 만든다)

- `Chunk.source_file`: `Data/raw` 기준 **상대경로**(posix). 예: `비상시조치.pdf`, `synthetic/manuals/M01_….md`, `synthetic/tables/error_codes.csv`.
- Markdown 매뉴얼(`*.md`, `synthetic/manuals/` 아래): `# N 장제목` = 장, `## N.N 제목`/`### N.N.N 제목` = 섹션(기존 청커의 번호 제목 규칙). `page_start/page_end`=장 번호, `page_label`=None.
  이미지 줄 `![…](../images/X.png)`은 본문에서 빼고 `figure_refs`에 `synthetic/images/X.png`(raw 기준 상대경로)로 넣는다. 캡션·범례 줄은 본문에 남긴다.
- CSV(utf-8-sig):
  - `tables/error_codes.csv` → `doc_type="error_code"`, `error_code`=대문자 코드(하이픈 유지), `equipment`, `meta={severity, manual_ref, maker, row}`.
  - `tables/failure_history.csv` → `doc_type="repair_report"`, `meta={id,date,location,equipment,error_code,result,downtime_min,manual_ref,team,row}`.
  - `tables/glossary.csv` → `doc_type="glossary"`, `meta={term,abbr,manual_ref,row}`.
  - 작성된 보고서 `Data/using/reports/*/*.md` → `doc_type="repair_report"`(B2), `source_file="reports/<id>/<name>.md"`.
- `Chunk.updated`: 재색인 때 직전 `chunks.jsonl`과 비교해 (doc_id, section_no) 본문 해시가 바뀐 섹션은 그날 날짜(YYYY-MM-DD), 그대로면 이전 값 유지. 처음 색인이면 None. 변경 목록은 `Data/using/changes.json`.
- 일반 검색(`HybridRetriever.retrieve`)은 `doc_type in {manual, error_code}`만. 조건에 `doc_type`이 있으면 그것만.
- `HybridRetriever.search_cases(query, k=3)` → 고장 이력(repair_report) 상위 k.
- `HybridRetriever.find_error_code(code)` → `Chunk | None` (BM25 메모리 청크에서 정확 일치, 하이픈·대소문자 무시).
- `HybridRetriever.has_error_codes` (bool), `HybridRetriever.glossary()` → `list[dict]`(term, abbr, definition, manual_ref).

## API (백엔드 트랙)

- `POST /chat`, `POST /chat/stream` — 요청 `ChatRequest`(image, user, form 추가). SSE: `meta` → `token`* → `sources`(payload: found, sources, file, warnings, cases).
  - 에러코드 질문이고 표에 코드가 있으면 LLM 없이 표 행으로 답한다(`route=error_code`), 출처 = 코드 행 + manual_ref 섹션.
  - `image`(data URL)가 있으면 `VLM_MODEL`(Ollama)로 사진 설명을 얻어 검색어에 붙인다. 모델이 없으면 경고만 붙이고 텍스트로 진행.
  - `warnings`: 고위험 작업(전차선·단전·접지·선로 출입·고압·구원연결 등) 문구 + 근거 부족 시 "관제·상급자 확인" 안내.
  - 보고서 양식: 질문 어휘로 F01~F05 선택(경위서→F02, 점검일지→F03, 작업계획서→F04, 인수인계→F05, 그 외 F01). `req.form`이 있으면 우선.
- `Source.url`: pdf → `/files/<source_file>#page=N`, md → `/library?f=<source_file>#s-<section_no>`, csv → `/library?f=<source_file>#r-<row>`, reports → `/reports/<id>/md`.
  `Source.figures`: `figure_refs` 중 이미지 확장자만 `/files/<path>` URL로.
- `POST /feedback` `FeedbackRequest` → `{ok:true}`. 저장 `Data/using/feedback.jsonl`.
- 감사 로그: 모든 질문을 `Data/using/audit.jsonl`에 (ts, user, session_id, question, route, found, chunk_ids, elapsed_ms).
- `GET /admin/stats` → `{total, by_day:{date:n}, by_route:{}, by_doc:{}, top_questions:[{q,n}], not_found:[{ts,q}], feedback:{up,down,recent:[…]}}`. `GET /admin` → `admin.html`.
- `GET /glossary` → `list[GlossaryItem]`.
- `GET /training/scenarios` → `list[ScenarioSummary]`(정답 제외). `POST /training/grade` `GradeRequest` → `GradeResponse`. `GET /training` → `training.html`.
- `POST /handover` `HandoverRequest` → `{file:{id,title}}` (F05 양식, LLM 요약).
- 자료실: `GET /library` → `library.html`; `GET /library/tree` → `list[LibraryItem]`; `GET /library/review?path=` / `POST /library/review` `ReviewRequest` → 검수 상태 저장 `Data/review/review.json`(git 추적, 사람이 한 검수 결과). 원본 파일 내용은 `/files/<path>`로 읽는다.
- `POST /stt` (multipart `audio`) → `{text}`; `faster-whisper` 미설치면 501.
- 세션: SQLite(`Data/using/sessions.db`, 표준 sqlite3)로 영속화. 인터페이스(`get`, `append`) 유지.

## 화면 (화면 트랙)

- 답변: `[n]` 칩, 출처 카드에 `url`로 원문 열기, `figures` 썸네일(이미지 없으면 숨김), `updated`가 있으면 "개정 YYYY-MM-DD" 배지, `warnings` 경고 박스, `cases` "과거 유사 사례" 카드.
- 번호 단계 답변 → 체크박스(A2). 체크 상태는 대화에 저장. "조치 보고서 만들기" 버튼 → 체크된 단계를 "조치 완료: …"로 붙여 보고서 요청.
- 👍/👎 + 의견 → `/feedback`.
- 음성: 마이크 버튼 → MediaRecorder → `/stt`(501이면 Web Speech API, 둘 다 없으면 숨김). 답변 읽어주기: `speechSynthesis`.
- 사진 첨부 버튼 → `image` data URL(긴 변 1280px로 축소).
- 용어 툴팁: `/glossary` 용어가 답변에 나오면 첫 등장에 점선 밑줄 + title.
- 사용자 이름(사번) 입력: localStorage, 요청 `user`로 전송.
- 사이드바 링크: 자료실(`/library`), 훈련(`/training`), 통계(`/admin`), 교대 인수인계서 만들기(최근 대화 → `/handover`).
- `library.html`: 왼쪽 트리(매뉴얼/표/양식/그림/시나리오), 오른쪽 뷰어(md 렌더 + 이미지, csv 표, docx는 같은 이름 .md 미리보기 + 다운로드, 이미지). 파일·섹션별 검수(맞음/틀림/메모). `#s-2.1`, `#r-12` 앵커로 스크롤·강조.
- 모바일: 360px에서 깨지지 않게.
