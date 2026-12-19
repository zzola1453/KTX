<div align="center">

<img src="docs/images/cover.webp" alt="코레일챗 채팅 화면: 열차 화재 시 차장 조치를 근거 번호와 함께 답하고 출처 카드·안전 경고를 보여 줌" width="100%">

# 코레일 현업 AX 에이전트

**사내 문서를 근거로 답하고 견적 검토·보고서·아침 안전교육을 처리하는, 내부망 설치형 로컬 LLM 에이전트**

<p>
  <img src="https://img.shields.io/badge/Status-MVP-orange.svg" alt="Status: MVP">
  <img src="https://img.shields.io/badge/Deploy-내부망_설치형-lightgrey.svg" alt="Deploy: 내부망 설치형">
  <img src="https://img.shields.io/badge/External_LLM_API-사용_안_함-success.svg" alt="External LLM API: 사용 안 함">
  <img src="https://img.shields.io/badge/tests-197_passed-brightgreen.svg" alt="tests: 197">
</p>

<p>
  <img src="https://img.shields.io/badge/Python%203.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/Ollama-000000?logo=ollama&logoColor=white" alt="Ollama">
  <img src="https://img.shields.io/badge/Qdrant-DC244C" alt="Qdrant">
  <img src="https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white" alt="Docker">
</p>

<a href="#1-소개">소개</a> · <a href="#2-미리보기">미리보기</a> · <a href="#3-동작-구조">동작 구조</a> · <a href="#4-화면">화면</a> · <a href="#5-기술-스택">기술 스택</a> · <a href="#6-시작하기">시작하기</a>

</div>

## 1. 소개

> **문제** 코레일 자료는 보안상 외부로 반출할 수 없어 밖에서 모델을 학습시켜 납품할 수 없고, 사내 GPT는 현업 업무에 쓰기엔 결과가 흔들림<br>
> **해결** 모델을 학습시키지 않고 내부망 서버에 설치해, 직원이 올린 문서를 그 자리에서 색인하고(RAG) 업무별로 정해진 처리 흐름에 따라 답·견적 검토·보고서·안전교육 자료를 만듦

<table>
  <tr>
    <th width="50%">① 근거 인용 질의응답</th>
    <th width="50%">② 보고서 작성</th>
  </tr>
  <tr>
    <td align="center"><img src="docs/images/chat.webp" alt="질문에 근거 번호를 단 답변과 출처 카드, 과거 유사 사례, 조치 보고서 만들기 버튼" width="420"></td>
    <td align="center"><img src="docs/images/report.webp" alt="매뉴얼 조치 기준 원문이 붙은 보고서와 미리보기·Word·.md 파일 카드" width="420"></td>
  </tr>
  <tr>
    <td>올린 문서를 검색해 근거 번호 <code>[n]</code>과 함께 답하고, 근거가 없으면 "찾을 수 없음"으로 답함</td>
    <td>"○○ 장애 보고서 작성해줘"라고 하면 공문서 양식 Word 파일(F00~F05)로 작성함</td>
  </tr>
  <tr>
    <th>③ 견적 검토</th>
    <th>④ 아침 안전교육 브리핑</th>
  </tr>
  <tr>
    <td align="center"><img src="docs/images/estimate.webp" alt="견적 금액·품셈 기준·차이율 요약과 항목별 과다·매칭 실패·물량 확인 필요 판정 표" width="420"></td>
    <td align="center"><img src="docs/images/briefing.webp" alt="작업계획서 내용을 사람이 확인·수정하는 입력 화면 (가상 계획서)" width="420"></td>
  </tr>
  <tr>
    <td>업체 견적서(엑셀)를 표준품셈 기준 금액과 비교해 과다·과소를 판정하고 실정보고서(F06) 초안을 만듦</td>
    <td>작업계획서 스캔본을 읽어 위험성평가를 펼치고 체크포인트·낭독 대본·음성·자막 영상을 만듦</td>
  </tr>
</table>

<sub>화면은 모두 검증용 교재 PDF와 가상 견적서·가상 작업계획서로 찍었습니다.</sub>

- **학습 없음, 외부 API 없음**: 로컬 LLM(Ollama)만 쓰고, 자료가 서버 밖으로 나가지 않음. 단, 브리핑 음성을 외부 음성 합성 서비스(Typecast)로 고르면 낭독 문장이 외부로 전송되므로 내부·민감 정보에는 로컬 엔진(MeloTTS)을 씀
- **자료실에서 바로 반영**: PDF·Word·엑셀·CSV·텍스트를 올리면 그 파일만 몇 초 만에 색인됨
- **섞어 답하지 않음**: 비슷한 섹션(터널/승강장, 한국철도공사/서울교통공사)을 섞는 오류를 근거 선택 단계로 막음 (섹션 혼동 통과율 0.64 → 0.93)
- **숫자는 코드가 계산**: 견적 금액·기준 금액·차이율은 코드가 계산하고, LLM은 애매한 공종을 후보 중에서 고르기만 함
- **보고서는 사실만**: 사용자가 말한 사실과 매뉴얼 원문만 쓰고, 하지 않은 조치는 "확인 필요"로 남김. 결재란·휴먼명조 본문·'끝.' 표시가 있는 공문서 양식으로 나옴
- **아침 안전교육**: 부산건축사업소 요청으로 시작. 위험성평가 코드(`공통-1,2 건축-1`)를 펼쳐 보호구·주의작업·비슷한 작업 사고사례(산업안전보건공단 공공데이터)·MSDS까지 한 번에 정리하고, 교육 기록은 3년 보관
- 고장코드 조회, 과거 유사 사례, 현장 사진·음성 질문, 상황 시나리오 훈련과 채점도 지원함

> 지금 들어 있는 자료는 검증용임. `Data/raw/비상시조치.pdf`는 철도차량운전면허 표준교재이고, `Data/raw/synthetic/`(매뉴얼·고장코드·품셈·견적서·양식)은 임의로 만든 가상 자료임. 실제 자료는 내부망 설치 후 코레일이 직접 올림.

### 추진 배경

1. 처음에는 코레일 매뉴얼·업무 데이터로 모델을 학습시켜 납품하려 함
2. 현업 미팅에서 보안상 데이터 반출이 불가하다는 답을 받음
3. 대신 **현업 업무 중 AX(AI 전환)가 가능한 부분을 모아 진행하자고 역제안**함. 내부망에 설치하고, 어떤 자료를 넣어도 그 자료를 근거로 답하고 문서를 작성하는 방향

| 현업 업무 | 상태 |
| --- | --- |
| 견적 검토 (표준품셈 기준) | 개발 완료 (철도 궤도공사·건축 타일·방수·칠공사 기준) |
| 보고서 작성 자동화 | 개발 완료 (공문서 양식) |
| 아침 안전교육 브리핑 | 개발 완료 (부산건축사업소 요청, 실제 위험성평가표·안전보건상 위험정보를 서버에 준비해야 함) |
| 매뉴얼·규정 질의응답 | 개발 완료 |
| 고장 대응 지원·교육 훈련 | 개발 완료 |

## 2. 미리보기

- 질문 → 근거 인용 답변 → 출처를 누르면 오른쪽 패널에 원문 PDF 해당 쪽 → "보고서 작성해줘" → Word 파일 카드
- 견적서 업로드 → 항목별 판정 표 → 실정보고서
- 작업계획서 업로드 → 사람이 OCR 초안 수정 → 검토 → 대본·docx·음성·영상

## 3. 동작 구조

```mermaid
flowchart LR
    subgraph S1["① 자료 · 직원"]
        direction TB
        UP(["🗂️ 자료실 업로드<br/>PDF·DOCX·XLSX·CSV·TXT"]) --> CHUNK["청킹<br/>번호 제목 기준 섹션"]
        CHUNK --> IDX[("Qdrant (bge-m3)<br/>+ BM25 (kiwipiepy)")]
    end
    subgraph S2["② 검색 · 코드"]
        direction TB
        Q(["👤 질문"]) --> ROUTE{"라우터<br/>에러코드·보고서·인사·모호"}
        ROUTE -->|"에러코드"| TABLE["고장코드 표 행<br/>LLM 없이 답"]
        ROUTE -->|"일반"| HYB["dense + BM25<br/>RRF 결합"]
        ROUTE -->|"모호"| ASK["되묻기"]
    end
    subgraph S3["③ 생성 · LLM과 사람"]
        direction TB
        SEL["🧠 근거 선택<br/>상황·기관·주체가 맞는 근거 ≤3"] --> GEN["🧠 답변 생성<br/>[n] 인용 필수"]
        GEN --> CITE["인용된 근거만 출처로"]
        GEN -->|"보고서"| DOCX(["📄 공문서 양식 Word"])
        CITE --> CHECK{{"🙋 출처 원문 확인"}}
    end
    S1 --> S2 --> S3
```

| LLM 기능 | 이 에이전트에서 하는 일 |
| --- | --- |
| 근거 선택 | 검색 상위 근거 중 질문의 상황·기관·주체에 맞는 것만 JSON으로 최대 3개 고름. 실패하면 원래 검색 결과를 그대로 씀 |
| 답변 생성 | 고른 근거만 보고 `[n]` 인용과 함께 답함. 근거에 없으면 정해진 "찾을 수 없음" 문구로 시작함 |
| 보고서 | 제목·발생 개요·조치 현황만 씀. '매뉴얼상 조치 기준'은 근거 원문을 코드가 그대로 붙임 |
| 견적 공종 매칭 | 과거 검토 기억·글자 유사도로 안 정해질 때만 후보 5개 중 하나를 고름 |
| 견적 원인 분석 에이전트 | 계산 결과를 바탕으로 단가 분해·대체 공종·업체 이력·매뉴얼을 조사하고 확인할 항목을 업체 질문으로 정리함. 수치·판정은 코드, 분석은 담당자 검토가 필요한 초안 |
| 브리핑 | 스캔 계획서 OCR(VLM), 검토 의견·체크포인트(근거 코드 필수)·낭독 대본 작성. 표에 없는 코드는 버림 |

| 원칙 | 맡는 일 |
| --- | --- |
| 🧮 계산·대조는 코드 | 검색 결합, 인용 파싱, 견적 금액·차이율, 위험성평가 코드 펼치기·보호구·공구, 사고사례 고르기 |
| 🙋 확인은 사람 | 출처 원문 확인, 계획서 OCR 초안 수정, 보고서·실정보고서 결재, 영상 삽화 선택 |
| 🧠 문장은 LLM | 근거에 묶인 답변·보고서 문장·검토 의견·대본. 근거에 없는 의견은 'AI 참고 의견'으로 따로 표시 |

- 질의는 `POST /chat`, `/chat/stream`(SSE), 상태는 `GET /health`로 확인함. 전체 API는 [docs/SETUP.md](docs/SETUP.md#api)
- 대화 맥락은 서버 sqlite 세션(최근 4턴)에, 대화 목록은 브라우저에 둠. 서버를 재시작해도 맥락이 이어짐
- 웹 화면은 빌드 도구·외부 CDN 없는 순수 HTML/CSS/JS (사내망 대비)
- 견적 검토·브리핑 처리 흐름은 [docs/FEATURES.md](docs/FEATURES.md)에 있음

### 성능 요약

| 항목 | 결과 |
| --- | --- |
| 검색 (hybrid RRF, 45문항) | Hit@1 0.956 · Hit@3 1.000 · MRR 0.974 |
| 생성 (qwen2.5:14b + 근거 선택, 50문항) | 답변률 1.00 · 거절률 1.00 · 인용 정확도 1.000 · 중앙 2.9초 |
| 섹션 혼동 (14문항 × 2회) | 근거 선택 없음 0.643 → 근거 선택 0.929 |
| 8GB GPU (qwen2.5:7b) | 혼동 통과율 0.857 · 중앙 2.0초 |
| 브리핑 OCR (qwen3.5:9b, 계획서 10건) | 위험성평가 코드·관리번호 10/10 · 쪽당 약 10초 |

평가 방법·모델 비교·남은 오답은 [docs/EVALUATION.md](docs/EVALUATION.md)에 있음. 평가 질문은 개발자가 쓴 것이라 실제 현장 질의보다 쉬울 수 있음.

### 저장소 구성

| 폴더 | 내용 |
| --- | --- |
| `app/ingest/` | PDF·DOCX·표 로더, 머리글 제거, 번호 제목 기준 청킹, 색인 파이프라인 |
| `app/retrieval/` | 임베딩, Qdrant, BM25, RRF 결합, 재순위화, 라우터, 동의어 확장 |
| `app/generation/` | 프롬프트, 근거 선택, 답변·인용 처리, 보고서 양식 채우기 |
| `app/services/` | 견적 검토, 자료실, 훈련, 사진·음성, 로그 |
| `app/briefing/` | 아침 안전교육: 위험성평가표 파싱, 계획서 OCR, 검토, 음성·영상, 사고사례 |
| `app/static/` | 채팅·견적·자료실·훈련·관리·브리핑 화면 |
| `scripts/` | 색인, CLI 질의, 평가, 양식 생성, Windows 서버 실행(`start.ps1`) |
| `eval/` · `tests/` | 평가 질문셋, pytest 197개 (외부 서비스 없이 실행) |
| `Data/` | 검증용 교재 PDF, 가상 자료, 품셈 CSV, 공공 사고사례 |
| `Context/` | 플랜, 성능 분석, 가상 자료 명세, 기능 계약 |

- 보안: 비밀값은 `.env`(커밋 제외)에만 둠. 코레일 실자료(`Data/코레일 자료/`)와 색인 결과·세션(`Data/using/`)은 git에 올리지 않음
- `/ingest`(전체 재색인)는 서버 PC(localhost)에서만 호출할 수 있음. 인증이 없으므로 신뢰할 수 있는 사내망에서만 띄움

## 4. 화면

| 주소 | 화면 | 내용 |
| --- | --- | --- |
| `/` | 채팅 | 근거 인용 답변, 출처 원문 패널, 보고서 작성(F00~F05), 사진·음성 질문 |
| `/estimate` | 견적 검토 | 견적서 업로드 → 철도/건축 기준 선택 → 항목별 비교 표 → 실정보고서(F06) |
| `/briefing` | 아침 안전교육 | 계획서 업로드 → OCR 초안 수정 → 검토 → 대본·docx(F07)·음성·자막 영상, 지난 브리핑 |
| `/briefing/illust` | 삽화 고르기 | 위험성평가 코드·작업 단계별 영상 삽화 후보 중 선택 |
| `/library` | 자료실 | 자료 올리기·지우기(올린 파일만 색인), 양식·매뉴얼 미리보기 |
| `/training` | 훈련 | 상황 시나리오 훈련과 채점 |
| `/admin` | 관리 | 질문 통계, 찾지 못한 질문, 답변 피드백 |
| `/docs` | API 문서 | FastAPI 자동 문서 |

## 5. 기술 스택

| 영역 | 기술 |
| --- | --- |
| LLM | ![Ollama](https://img.shields.io/badge/Ollama-000000?logo=ollama&logoColor=white) `qwen2.5:14b`(기본) · `qwen2.5:7b`(8GB GPU) · `qwen3.5:9b`(브리핑 OCR·검토) · `qwen2.5vl:7b`(현장 사진, 선택) |
| 검색 | `bge-m3` 임베딩 · ![Qdrant](https://img.shields.io/badge/Qdrant_1.19-DC244C) · BM25 + kiwipiepy · RRF · (선택) bge-reranker |
| 서버 | ![Python](https://img.shields.io/badge/Python_3.11%2B-3776AB?logo=python&logoColor=white) ![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white) · SSE · sqlite 세션 |
| 화면 | ![HTML5](https://img.shields.io/badge/HTML5-E34F26?logo=html5&logoColor=white) ![CSS3](https://img.shields.io/badge/CSS3-1572B6?logo=css&logoColor=white) ![JavaScript](https://img.shields.io/badge/Vanilla_JS-F7DF1E?logo=javascript&logoColor=black) (빌드 도구·CDN 없음) |
| 문서 | PyMuPDF · python-docx · openpyxl · olefile(hwp) |
| 음성·영상 | MeloTTS 한국어(전용 환경) / Windows SAPI 대체 · faster-whisper(서버 음성 인식, 선택) · Pillow + ffmpeg · SDXL(삽화 후보, 오프라인) |
| 데이터 | 2026 표준품셈 · 대한건설협회 시중노임 · 산업안전보건공단 SIF 사고사례(공공데이터) |
| 실행 | ![Docker](https://img.shields.io/badge/Docker_(Qdrant)-2496ED?logo=docker&logoColor=white) · Windows 서버 `scripts/start.ps1` · pytest |

## 6. 시작하기

```bash
git clone https://github.com/zzola1453/KTX.git
cd KTX

docker compose up -d                              # Qdrant :6333
ollama pull bge-m3 && ollama pull qwen2.5:14b     # 8GB GPU면 qwen2.5:7b (+ .env에 EMBED_ON_CPU=true)

python -m venv .venv && source .venv/bin/activate # Windows: .venv\Scripts\activate
pip install -e ".[dev,stt,briefing]"              # stt: 서버 음성 인식, briefing: 브리핑 음성·영상
cp .env.example .env                              # LLM_MODEL을 받은 모델로 맞춤 (커밋하지 않음)

pytest                                            # 외부 서비스 없이 실행
python scripts/ingest.py                          # Data/raw 색인 (clone 후 한 번 필수)
uvicorn app.main:app --port 8000                  # http://127.0.0.1:8000/
```

- 사양별 모델 선택, OS별 Docker·Ollama 설치, 설치 확인, 문제 해결, CLI·API는 [docs/SETUP.md](docs/SETUP.md)에 있음
- Windows 서버 PC는 `powershell -ExecutionPolicy Bypass -File scripts\start.ps1` 하나로 Qdrant와 서버를 사내망용으로 띄움
- CI(테스트·보안 검사)는 모든 푸시·PR에서 돎. 팀 GPU PC 자동 배포는 준비만 돼 있고 꺼져 있음 ([docs/DEPLOY.md](docs/DEPLOY.md))
- 인터넷 없는 내부망 Windows 서버는 오프라인 설치 묶음으로 설치·갱신함: 인터넷 PC에서 `scripts\offline\pack.ps1` → 서버에서 `install.ps1` ([docs/OFFLINE.md](docs/OFFLINE.md))
- 서비스 주소는 `localhost` 대신 `127.0.0.1`로 둠 (Windows에서 IPv6 시도로 연결마다 약 2초 지연)
- 아침 안전교육은 `6. 위험성평가표.hwpx`·`5. 안전보건상 위험정보.hwp`(코레일 자료, git 미추적)가 있어야 동작함. 안전교육 화면 맨 위 **위험성평가 자료**에서 올리면 `Data/코레일 자료/코레일 자료/`에 저장됨(파일 이름은 달라도 됨, 경로는 `app/config.py`). 모델은 `ollama pull qwen3.5:9b`
- 다음 단계: 내부망 설치 → 현업이 실제 매뉴얼·품셈·양식 업로드 → 실제 질문으로 평가셋 재작성 → 보고서 양식을 코레일 실제 양식으로 교체(자리표시자 `{{제목}} {{보고일시}} {{본문}}`만 지키면 됨)
