# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 개요

설비 긴급 보수·유지관리 지원 챗봇 MVP. 사내 매뉴얼을 RAG로 검색하고 **로컬 LLM(Ollama)** 이 근거를 인용해 답한다. 외부 LLM API는 쓰지 않는다.

**모델을 학습시키지 않는다** (코레일 자료는 외부 반출 불가). 내부망 서버에 설치한 뒤 직원이 자료실에서 올린 문서를 색인해 답한다(`POST /library/upload` → `pipeline.add_file`, 그 파일만 임베딩). 견적 검토(`app/services/estimate.py`, `/estimate`)는 품셈·노임·자재 단가 CSV로 금액을 코드가 계산하고 LLM은 공종 매칭에만 쓴다.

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

pytest
pytest tests/test_chunker.py::test_이름          # 단일 테스트
```

출처 정확성은 `citation_acc`(하나라도 맞으면 통과)보다 `citation_precise`(표시되는 출처 전부가 정답)와 `no_cite_marks_rate`로 본다. 평가 결과는 `eval/results/`에 타임스탬프 JSON(+ `eval.py`는 Markdown도)으로 저장된다.

## 아키텍처

### 질의 경로 (`ChatService.prepare` → `app/generation/chat.py`)

```
질문 → route()          보고서 작성 요청이면 kind="report"(아래 웹 UI 참고). 에러코드 정규식 감지 → Route(kind, dense/sparse 가중치, Qdrant 필터 conditions, org_hint)
                        인사·감사·챗봇 자체 질문은 kind="meta" → 검색·LLM 없이 prompts.meta_answer() 고정 답변
                        일반어(설비·고장)만 있고 구체 설비 어휘가 없으면 kind="clarify" → CLARIFY_ANSWER로 되묻고 세션에 남김
                        (VAGUE_RE/SPECIFIC_RE를 고치면 평가 질문이 clarify로 빠지지 않는지 확인할 것)
     → _search_query()  후속 질문("그럼…"으로 시작하거나 DOMAIN_RE 설비 어휘가 없음)일 때만 직전 사용자 질문을 붙임.
                        새 주제에 붙이면 직전 주제 섹션이 섞인다. 후속 질문이면 답변 프롬프트에도 "(앞 질문: …)"을 적는다(7b가 이력만으론 못 이음)
     → HybridRetriever  dense(Qdrant/bge-m3) + BM25(kiwipiepy) → RRF(k=60) → (선택) cross-encoder rerank
                        BM25 질의만 Data/synonyms.json으로 확장(synonyms.py, "불/NNG"처럼 품사 지정 가능). 재색인 불필요.
                        매뉴얼에 이미 나오는 말은 넣지 말 것 — 정전→단전을 넣었더니 옆 섹션이 끌려와 hybrid Hit@1이 떨어졌다
                        BM25 질의에서는 한 글자 용언(가·있·되)을 뺀다 — 매뉴얼 문체에 드물어 IDF만 높아 엉뚱한 섹션이 1위로 올랐다(h04)
                        → org_hint가 있으면 prefer_org로 다른 기관 섹션만 뒤로 민다(지목 기관을 앞으로 끌면 무관한 섹션이 올라옴)
     → EvidenceSelector LLM이 JSON 스키마로 상위 근거 중 상황·기관·주체가 맞는 것만 최대 3개 선택
     → 프롬프트 조립     SYSTEM_PROMPT + 최근 4턴 이력 + <근거> 블록
     → LLM.chat/stream
```

### 설계상 알아둘 점

- **근거 선택(`selector.py`)이 이 프로젝트의 핵심 개선점.** 비슷한 섹션(터널/승강장, 한국철도공사/서울교통공사)을 LLM이 섞어 답하는 문제를 잡는다. 섹션 혼동 통과율 0.64 → 0.93. 실패하거나 빈 선택이면 원래 hits를 그대로 통과시킨다(fail-open). `SELECT_ON=false`로 끌 수 있다.
- **인용 기반 출처 필터링.** LLM 답변의 `[n]` 표기(`[1-2]` 범위, `[1, 2]` 나열 포함 — `chat.cite_numbers`와 `app.js`의 `citeNums`를 함께 고칠 것)를 파싱해 실제로 인용된 근거만 `sources`에 넣는다(`cited_hits`). `found` 여부는 답변이 `NOT_FOUND` 상수로 시작하는지로 판정한다(`is_found`). 즉 **`prompts.py`의 규칙 4(인용 표기)와 규칙 2(NOT_FOUND 문구)를 바꾸면 API 응답 계약과 평가 지표가 같이 깨진다.**
- **7b 보정(`chat.py`)**: 근거 선택이 근거를 골랐는데(weak 아님) NOT_FOUND로 답하면 `RETRY_PROMPT`로 한 번 더 묻는다(`_doubtful`/`_retry`). `[6.3.3]`·`[M01 2.1]`·`[근거 1]` 인용은 `fix_cites`가 `[n]`으로 고친다(스트리밍은 `]`까지 모아서). `qwen3.5:9b`는 이 PC(8GB)에서 일부 CPU로 돌아 중앙 24초(7b 4초) — 거절률만 0.8→1.0, 나머지 지표는 같거나 낮아 7b 유지. 2026-12 비교(근거 선택 포함): qwen3:14b는 거절 1.0·키워드 재현율 0.956으로 Gemini 3.5 Flash-Lite와 비슷하나 같은 문서 안의 옆 섹션을 보충으로 붙여 citation_precise가 낮다(0.889). exaone3.5:7.8b는 문서 밖 질문 거절 0.2로 부적합.
- **근거 선택은 첫 근거와 같은 문서만 남긴다**(`cross_doc_dropped`). 문서마다 같은 상황을 다른 기준으로 적으면(축전지 74V·84V) 한 답에 섞였다.
- **외부 모델 비교(`RemoteLLM`)**: `--model gemini:<모델>`·`openai:<모델>`이면 OpenAI 호환 API(`.env`의 `GEMINI_API_KEY`·`OPENAI_API_KEY`). 평가 전용 — 공개 교재·가상 자료만, 사내망 배포 `.env`에는 넣지 않는다. Gemini 무료 등급은 Flash 하루 20회라 평가 불가, Flash-Lite는 됨. GitHub Models는 2026-07 종료.
- **서비스 조립은 `app/deps.py` 한 곳.** API·CLI·평가 스크립트가 모두 `build_service` / `build_retriever`를 쓴다. 새 컴포넌트는 여기에 연결한다. 재색인 후에는 `reset_service()`가 BM25 인덱스를 다시 읽는다(세션 이력은 유지).
- **세션은 sqlite**(`SessionStore`, `Data/using/sessions.db`, 최근 4턴, 최대 1000세션 LRU). 서버 재시작 후에도 남는다. CLI·평가·테스트는 `:memory:`.
- **VRAM 8GB 환경**: LLM과 bge-m3가 GPU에서 서로 밀어내며 질문마다 재로딩된다. `EMBED_ON_CPU=true` + `LLM_MODEL=qwen2.5:7b`. `KEEP_ALIVE`(기본 24h)와 서버 시작 시 `_warm_up`이 모델을 미리 올린다(warm-up의 `num_ctx`가 질문과 다르면 첫 질문에서 재로딩됨).
- **`/ingest`는 localhost만 허용**(사내망 배포 시 재색인 중 전체 검색 중단 방지). 같은 PC 프록시(`tailscale serve`·터널)를 거치면 127.0.0.1로 보이므로 프록시 헤더가 있으면 거절(`_from_server_pc`). 밖에서 접속은 Tailscale(`docs/DEPLOY.md`), 공개 링크·funnel 금지(인증 없음). Windows 서버는 `scripts/start.ps1`로 실행.
- **내부망 오프라인 설치**(`scripts/offline/`, `docs/OFFLINE.md`): 인터넷 PC에서 `pack.ps1`이 소스(git archive)·nuget 파이썬·wheel(같은 파이썬으로 `pip wheel`)·qdrant.exe·OllamaSetup·모델 manifest/blob·(선택) `.venv-tts`+HF 캐시·코레일 자료를 `dist/ktx-offline-<커밋>/`에 묶고(저장소 밖에서 offline 폴더만으로 실행하면 `-Repo`를 임시 폴더로 clone해 묶고 실행 위치에 출력), 서버에서 `install.ps1`이 `C:\ktx`에 설치·갱신한다(관리자 불필요). 갱신은 robocopy `/MIR`이되 `.env`·`.venv`·`tools`·`Data\using`·`Data\raw\uploads`·`review.json`·코레일 자료는 제외. git이 없어 `/health`의 `commit`은 `VERSION` 파일(`main._commit`). `start.ps1`은 `tools\qdrant\qdrant.exe`를 먼저 쓰고 Ollama가 없으면 `ollama serve`를 띄운다. Windows PowerShell 5.1 대상이라 스크립트는 UTF-8 BOM, `?:`·`??` 금지, 외부 명령 stderr는 `Invoke-Quiet`로.
- **임의 생성(가상) 자료**: `Data/raw/synthetic/`(매뉴얼 M01~M07 .md, 고장코드·고장이력·용어집 CSV, 훈련 시나리오, 양식 F01~F05, 그림). 명세 `Context/synthetic_spec.md`, 그림 프롬프트 `Context/image_prompts.md`, 기능 계약 `Context/feature_contract.md`. 실데이터가 오면 폴더를 지우고 재색인.
- **일반 자료**: 이름을 모르는 표(CSV·XLSX)는 `load_any_table`(첫 열 값이 같은 행끼리 한 청크), docx·txt는 `load_docx`/`load_text` → `chunk_pages`(번호 제목 없으면 1000자씩). 보고서 요청에 사고 어휘 없이 요약·검토를 청하면 `F00` 검토보고서(`GENERAL_REPORT_PROMPT`, `ground_report`·매뉴얼 원문 첨부 생략).
- **견적 검토**: `pumsem_<연도>.csv`(long format: 공종 × 노무/재료/경비 항목) + `wages_<연도>.csv` + `materials_<연도>.csv`, 최신 연도 자동. 공구손료는 노무비의 3%(`TOOL_RATE`). 품셈 기준은 `catalog`로 고른다: 철도(`Data/raw/pumsem/rail/`, 2026 표준품셈 궤도공사)·건축(`Data/raw/pumsem/building/`, 2026 표준품셈 타일·방수·칠공사 102개 공종, `scripts/pumsem_building_2026.py`가 만듦 — 노임은 대한건설협회 2026 상반기, 재료·장비 단가는 비어 있어 기준 금액은 노무비+공구손료라 재료 포함 견적은 과다로 나오기 쉬움). 건축 실자료가 없으면 `Data/raw/synthetic/pumsem_building/`(가상)을 쓴다. 결과·이력은 `Data/using/estimates/`. 실정보고서 양식 `F06`(`scripts/make_forms.py`).
- **아침 안전교육 브리핑**(`app/briefing/`, `/briefing`, 부산건축사업소 요청): 작업계획서에 번호로만 적힌 위험성평가(`공통-1,2 건축-1`)를 펼쳐 검토·체크포인트·낭독 대본·docx(F07)·음성·슬라이드 영상을 만든다.
  - 자료: `Data/코레일 자료/`(git 미추적, 개인 연락처 포함). 저장소·설치 묶음에 넣지 않고 사업소가 안전교육 화면의 '위험성평가 자료'에서 올린다(`POST /briefing/source`, 확장자로 종류 판별 .hwpx=위험성평가표·.hwp=위험정보, `check_source`가 코드를 하나도 못 찾으면 거절, 이전 파일은 `.bak`, 저장 후 `reload_risk_table`). `6. 위험성평가표.hwpx`(코드 56개, 같은 코드가 여러 표로 이어지면 합침) + `5. 안전보건상 위험정보.hwp`(코드별 공정·장비·MSDS 제품명·작업수칙, `hwp_text.py`가 olefile로 읽음). `risk_table.json`에 캐시.
  - 계획서는 스캔 PDF라 `plan_reader`가 쪽마다 VLM(`VLM_MODEL`)으로 읽고 관리번호로 건을 나눈다. 결과는 초안 — 화면에서 사람이 고친 뒤 검토.
  - `review.build_briefing`: 코드 펼치기·보호구·공구는 결정적, LLM은 검토 의견·권고 코드(코드 enum)·체크포인트(근거 코드 필수, 표에 없는 코드는 버림)·대본. LLM 실패 시 코드별 첫 위험요인으로 fail-open.
    - `reattribute`: 모델이 내용은 맞고 근거 코드만 엉뚱하게 붙이는 일(사다리 주의사항에 설비-3)을 코드 이름·작업내용 단어 일치로 바로잡는다. 모델 코드가 문장과 전혀 안 맞고 다른 코드 이름이 **제목**에 나올 때만 바꾼다(본문 겹침만으로 바꾸면 '바닥'·'이동' 같은 우연한 겹침으로 오히려 틀림). 이름 단어는 형태소 분석을 거치지 않는다(kiwi가 '드릴'을 '드리다'로 읽음).
  - 음성은 MeloTTS 한국어(`TTS_ENGINE=melo`, MIT). 의존성이 서버 환경(3.12)과 안 맞아 전용 환경 `.venv-tts`(Python 3.10, `scripts/setup_tts.ps1`)의 `melo_worker.py`를 서버가 띄워 두고 JSON 줄로 주고받는다(서버 시작 때 warm-up 7초, 문장당 약 0.4초). 전용 환경이 없거나 실패하면 Windows 'Microsoft Heami'(sapi)로 대신. Windows에서 g2pkk가 찾는 eunjeon(C++ 빌드 필요)은 `scripts/tts_env/eunjeon.py`(mecab-python3 + mecab-ko-dic)로 대신한다 — python-mecab-ko는 폴더 이름이 mecab-python3와 대소문자만 달라 둘 다 깨짐.
    `TTS_ENGINE=typecast`(+ `TYPECAST_API_KEY`, `TYPECAST_VOICE_ID`)는 타입캐스트 클라우드 API — 낭독 문장(위험성평가 내용)이 외부로 나가고 인터넷이 필요해 사내망 배포용이 아니다(로컬 시연용). 실패하면 sapi.
  - 음성·영상은 작업자 하나(`_media_pool`)가 순서대로 만든다. 만들던 중 서버가 꺼져 `pending`으로 남은 건은 서버 시작 때 `resume_pending`이 다시 만든다.
  - `speakable`이 음성 엔진에 넘기기 전 괄호 빼기·`;`→마침표·`4번째`→넷째·`공통-11`→공통 십일번·`2인 1조`→이인 일조·`3명`→세 명·영문 약어를 푼다. 영상은 Pillow 카드 + `imageio-ffmpeg`. 대본 `script_parts`와 슬라이드가 1:1.
    작업 프로세스에는 JSON을 ASCII(`\uXXXX`)로 보낸다 — Windows에서 자식 표준입력이 cp949로 읽혀 UTF-8 한국어가 깨진 채 합성됐다(문장 길이가 반으로 나오면 의심).
  - 자막(`BRIEFING_SUBTITLES`, 기본 켬): `video.caption_chunks`가 대본을 문장(2줄 넘으면 쉼표·어절)으로 나누고 조각마다 음성을 따로 만들어 길이를 잰다. 조각마다 카드 아래 띠에 자막을 박은 그림을 만들고, 그림 목록(concat, duration)과 전체 wav를 ffmpeg 한 번에 인코딩한다(구간 mp4를 이어 붙이면 AAC 경계에서 소리가 튐). 같은 시간으로 `브리핑.srt`도 쓴다. 화질은 검토 전 화면에서 720p/1080p를 고른다(`video_res`, 기본 1080p — 회의실 TV에 720p를 전체 화면으로 띄우면 흐림. 다시 만들기 때도 고름) — 1080p는 같은 배치를 1.5배로 그린다(`video.card(scale=)`, 숫자는 모두 1280×720 기준). 작게 그려 키우면 글자가 흐려서. 만드는 시간은 비슷(14장 27초), 파일은 약 1.3배. 인코딩은 crf 18 + bt709 색 표시(`setparams` — 출력 옵션 -color_primaries는 concat 입력에서 무시됨). crf를 더 낮춰도 yuv420p 색 해상도가 상한이라 효과 없음(측정). `cardNN.png`(화면 미리보기)는 자막 없는 카드. `pip install -e ".[briefing]"`.
  - 영상 카드 삽화: 코드별로 사람이 고른 그림만 쓴다(`app/briefing/illust/<코드>.jpg`, git 추적). 브리핑 때 새로 생성하지 않는다 — 안전 자세가 틀린 그림(사다리 꼭대기에 두 명 등)이 실제로 나와서. 후보는 이미지 전용 환경 `.venv-img`(Python 3.12, diffusers + SDXL base 1.0, 상업 사용 가능 라이선스)에서 `scripts/make_illustrations.py`가 `scripts/illust_prompts.json`(영어 장면 설명, SDXL은 한국어를 못 읽음)으로 `Data/using/illust_candidates/`에 만든다(장당 약 5.5초, 시작 때 Ollama 모델을 GPU에서 내림). `/briefing/illust`에서 고른다. 작업 단계 그림(`단계-N`, 40개)은 `app/briefing/step_illust.json`(키워드·영어 장면)으로 `make_illustrations.py --work`가 만들고 같은 화면에서 고른다. `illust.step_image`가 계획서 작업 줄의 작업명(':' 앞)에 맞는 작업 종류 그림을 먼저, 없으면 공통 단계(재료준비·정리정돈…) 그림을 붙인다. 프롬프트에 'poster'를 넣으면 여러 칸 콜라주가 나와 'single scene'과 negative 'collage, multiple panels'로 막았다.
  - 모델은 `BRIEFING_VLM_MODEL`·`BRIEFING_LLM_MODEL`(기본 둘 다 qwen3.5:9b, 채팅 모델과 별개). 평가 `python scripts/eval_briefing.py --ocr --review`(정답 `Data/코레일 자료/briefing_gold.json`, 계획서 10건): qwen3.5:9b OCR 코드·관리번호 일치 10/10(3회 반복 모두), 쪽당 약 10초 / 검토 중앙 12.8초. gemma4:12b OCR 5/10, gemma3:4b 0/10, qwen2.5:14b 검토 20.7초에 무관한 코드 권고.
  - OCR 쪽마다 `header`(첫 쪽 여부)를 받는다. 계속 쪽에서 모델이 앞 건 관리번호를 지어내 계획서가 잘못 나뉘던 문제 때문 — 계속 쪽은 위험요인·위험성평가·수칙·전달사항만 합친다.
  - 영상 구성(`outputs.slides_for`): 표지 → 오늘 작업 순서(`step_slides`: 계획서 `steps`를 `review.display_steps`가 '□ 작업순서 -' 글머리를 떼고 '작업방법' 칸에서 끊고 화살표 →·⇒를 맞춤. 계획서는 대개 '작업명: 흐름' 한 줄이 작업 하나라 줄마다 카드 한 장 — 작업명 제목, 흐름 글머리, 오른쪽에 작업 단계 그림. 대본은 줄별 `script_steps` — 모델이 단락 수를 가끔 틀려 카드 수와 다르면 한 번 더 요청) → 오늘의 주의작업(위험정보의 안전작업허가증 필요·재해 건수, `caution_codes`) → 비슷한 작업 사고사례(`case_slides`) → 보호구 → 체크포인트 → MSDS·작업수칙(오늘 작업 코드만, 제품 단위로 중복 제거) → 전달사항·마무리. 주의작업·보호구·MSDS 대본은 자료에서 만든 고정 문장.
  - 위험정보(5번)에서 `process_steps`(표준 공정순서 흐름도: '↓' 앞뒤 줄, 장비·수량 줄 제외), `permit_needed`, `accident_record`(건수만 — 원본에 사고 경위는 없음), `chemical_lines`(장비 사양·'공구 매뉴얼' 제외)를 뽑는다. 위험성평가표의 '위험성의 수준' 칸은 319개 항목 전부 '현행유지'라 쓰지 않는다.
  - 작업순서 의견은 모델에 넘긴 표준 공정순서의 코드(계획서 코드 + `related_codes`: 작업명에 이름이 나오는 작업 코드)를 인용한 것만 남긴다(`_grounded`). 계획서에 공통 코드만 적힌 경우가 많아 관련 코드를 넣는다 — 안 넣으면 모델이 받지도 않은 코드의 표준 공정순서를 지어 인용했다. 계획서에 있는 코드를 '누락'이라 한 의견은 `_opinions`가 버린다. 체크포인트는 코드당 둘까지.
  - 비슷한 작업 사고사례(`app/briefing/cases.py`): 우리 자료엔 재해 건수만 있어 산업안전보건공단 '사망사고 고위험요인(SIF) 아카이브'(공공데이터, 이용 제한 없음) 실제 사고를 붙인다. `python scripts/fetch_sif_cases.py`가 인터넷 되는 PC에서 전부 받아 `Data/public/sif_cases.jsonl`(git 추적, 건설업 3,459 + 전업종 2,573건)에 둔다 — 사내망 서버는 API를 부르지 않는다. 인증키는 `.env`의 `DATA_GO_KR_KEY`. 호출 주소는 명세서(hwp)와 달리 `/B552468/sifArchive/view`(빼면 오류 12 '서비스 없음'), cateSeCd 0=건설업·1=전업종, 검색어 필수라 '%'로 전부.
    고르기는 LLM 없이 코드별 검색어(`TERMS`, 사람이 고른 말): 기인물·고위험작업 상황·건설업 공종 분류 중 하나와 사고 개요에 **둘 다** 나와야 후보(분류에만 있으면 다른 작업 중 사고, 개요에만 있으면 우연 겹침). 전업종의 분류는 업종명(위생용종이제품제조업)이라 안 본다. '바닥'·'판넬'·'천공'처럼 흔한 말은 엉뚱한 사고를 끌어와 뺐다. 검색어 없는 코드(이동·출퇴근·사무)엔 안 붙임. 주의작업 → 체크포인트 → 계획서 코드 순으로 코드당 하나, 최대 2건. 원문은 요약하지 않고, 낭독만 ○○→'한', 재해자→작업자. 테스트는 autouse 픽스처로 실제 파일을 안 읽는다.
  - 교육 기록: `result.json`·docx는 `BRIEFING_KEEP_DAYS`(기본 1095일), 음성·영상·카드는 `BRIEFING_MEDIA_DAYS`(기본 7일) 뒤 `outputs.purge`가 지우고 media.status=expired. 기간은 `created`로 센다(result.json은 음성 생성 뒤 다시 써져 수정 시각이 틀림). 지난 브리핑 목록 `GET /briefing/history?q=`, 다시 열기 `/briefing/{id}/result`, 지운 음성·영상 다시 만들기 `POST /briefing/{id}/media`(LLM 안 부름). F07에 참석자 서명 20칸.
  - 검토의 작업순서·안전조치 의견은 근거에 묶이지 않아 docx·화면 모두 'AI 참고 의견'으로 따로 표시(`OPINION_NOTE`). 위험성평가표 대조 결과(없는 코드·권고 코드)는 분리. 실제로 계획서에 있는 공통-5를 "누락"이라고 쓴 예가 있었다.
  - 원본 위험성평가표 일부 코드(예: 공통-5)는 위험요인과 대책 칸이 원본에서 어긋나 있다(파서 문제 아님).
- **에러코드**: 질문의 코드가 `error_codes.csv`에 있으면 LLM 없이 표 행 + manual_ref 섹션으로 답한다(`chat.error_code_answer`). 고장 이력(`repair_report`)·용어집(`glossary`)은 일반 검색에서 빠지고 `search_cases`/`glossary()`로만 쓴다.
- **평가**: `eval/qa_golden.jsonl`·`qa_confusion.jsonl`은 PDF 섹션 번호만 정답으로 본다. 가상 매뉴얼이 같은 주제(화재·정전·승강장)를 다뤄 수치가 낮게 나온다(hybrid hit@1 0.867, 혼동 0.786). 가상 자료는 `python scripts/eval.py --set synthetic`(`eval/qa_synthetic.jsonl`, 정답 형식 "M01 2.1" — 같은 문서의 그 절·하위 절이면 정답): hybrid hit@1 0.968, 키워드 재현율 0.893.

### 웹 UI (`app/static/`, 코레일챗 / ko-chat)

빌드 도구·외부 CDN 없는 순수 HTML/CSS/JS(사내망 대비). `GET /`가 `index.html`을 주고, `/chat/stream` SSE를 `fetch`로 직접 파싱한다(EventSource는 POST 불가).
- 대화 목록은 브라우저 localStorage(`ko-chat:v1`), 대화 맥락은 서버 세션(`session_id`)에 있다. 서버를 재시작해도 맥락이 이어진다(sqlite 세션).
- 답변의 `[n]` 칩은 `Source.ref`로 출처 카드와 연결된다. 출처 카드는 `/files/<원본>#page=N`으로 원문 PDF 쪽을 연다(`/files`는 `Data/raw` 정적 마운트).
- 보고서: "○○ 보고서 작성해줘"(문서 어휘 + 요청형 어미, `router.is_report`)면 `kind="report"`(기관 미지정 시 한국철도공사 우선).
  - 검색: 요청 표현을 뺀 진술을 LLM이 매뉴얼 용어 검색어로 바꾼다(`REPORT_SEARCH_PROMPT`, "뛰어들어 사망" → "사상 사고"). 주제가 없으면 직전 질문.
  - 생성: 모델은 제목·발생 개요·조치 현황만 쓰고(사용자가 말한 사실만, 안 한 조치는 "확인 필요"), '3. 매뉴얼상 조치 기준'은 `manual_section`이 근거 원문을 그대로 붙인다(7b 요약은 항목을 빠뜨리거나 지어냄). 모델은 오늘 날짜를 몰라 질문 끝에 `(작성 시점: …)`을 붙인다.
  - 파일: `report.save_report`가 `app/templates/report_template.docx`(임의 코레일 양식: 결재란·문서번호·보고일시…, 자리표시자 `{{제목}} {{보고일시}} {{본문}}`)를 채워 `Data/using/reports/<id>/`에 .docx와 .md(채운 docx를 변환, 미리보기용)를 쓴다(7일 보관). 양식(F01~F06·기본 양식)은 `scripts/make_forms.py`가 공문서 모양으로 만든다(A4, 제목 HY헤드라인M·본문 휴먼명조·표 맑은 고딕, 글머리 ○, '끝.'). Word로 직접 고쳐도 된다.
  - UI: 응답 `file`({id,title}) → 파일 카드(미리보기·Word·.md), `GET /reports/<id>/docx|md`.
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
- `eval/qa_confusion.jsonl`: `{id, split: dev|holdout, question, gold, must, forbid, note}` — `must` 포함 + `forbid` 미포함 + 인용 섹션이 모두 `gold` 안일 때만 통과.
