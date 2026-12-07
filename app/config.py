from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    # localhost가 아니라 127.0.0.1: Windows는 localhost를 IPv6(::1)로 먼저 시도해 IPv4만 받는 서버에
    # 연결할 때마다 약 2초씩 기다린다 (Qdrant·Ollama 호출마다 누적돼 답변이 수 초 느려졌음).
    ollama_url: str = "http://127.0.0.1:11434"
    llm_model: str = "qwen2.5:14b"
    embed_model: str = "bge-m3"
    # VRAM이 작으면(8GB 등) 임베딩 모델과 LLM이 GPU에서 서로를 밀어내며 질문마다 다시 로드된다.
    # true면 임베딩을 CPU에서 돌려 LLM만 GPU에 남긴다 (질문 1개 임베딩은 CPU로도 충분히 빠름).
    embed_on_cpu: bool = False
    # 모델을 메모리에 붙잡아 두는 시간. Ollama 기본값(5분)이면 한가할 때마다 내려가 첫 질문이 느려진다.
    keep_alive: str = "24h"
    llm_temperature: float = 0.1
    llm_num_ctx: int = 8192
    # 외부 모델 비교 평가 전용(RemoteLLM). 공개·가상 자료로만 쓰고 사내망 배포 .env에는 넣지 않는다.
    gemini_api_key: str = ""
    openai_api_key: str = ""

    qdrant_url: str = "http://127.0.0.1:6333"
    qdrant_collection: str = "manuals"

    retrieve_top_k: int = 20
    final_top_k: int = 5
    rrf_k: int = 60
    rerank_on: bool = False
    rerank_model: str = "BAAI/bge-reranker-v2-m3"
    select_on: bool = True  # 답변 전 LLM 근거 선택 단계 (섹션 혼동 방지)

    vlm_model: str = "qwen2.5vl:7b"  # 현장 사진 설명 (Ollama 비전 모델). 없으면 경고만 붙이고 텍스트로 검색
    stt_model: str = "small"  # faster-whisper 모델 (pip install -e ".[stt]"). CPU int8로 돈다

    raw_dir: Path = ROOT / "Data" / "raw"
    using_dir: Path = ROOT / "Data" / "using"
    review_path: Path = ROOT / "Data" / "review" / "review.json"  # 자료실 검수 결과 (사람이 한 일이라 git 추적)
    # 질의 확장용 동의어 사전 (없으면 확장 안 함). 형식은 app/retrieval/synonyms.py 참고
    synonyms_path: Path = ROOT / "Data" / "synonyms.json"

    # 아침 안전교육 브리핑 (app/briefing). 코레일 실자료라 git 미추적 폴더에 둔다
    korail_dir: Path = ROOT / "Data" / "코레일 자료" / "코레일 자료"
    risk_table_name: str = "6. 위험성평가표.hwpx"  # 코드(건축-1 …)별 유해위험요인·현재 안전조치
    hazard_info_name: str = "5. 안전보건상 위험정보.hwp"  # 코드별 공정순서·기계기구·화학물질·작업수칙
    # 브리핑 전용 모델. 계획서 10건 평가(scripts/eval_briefing.py)에서 qwen3.5:9b가 OCR 코드 일치 10/10(qwen2.5vl 대신 쓸 수 있는
    # gemma4:12b 5/10, gemma3:4b 0/10)이고, 검토도 qwen2.5:14b보다 구체적이고 빠르다(중앙 12.8초 vs 20.7초). 한 모델로 둘 다 하면 GPU 교체가 없다
    briefing_vlm_model: str = "qwen3.5:9b"
    briefing_llm_model: str = "qwen3.5:9b"
    briefing_font: Path = Path("C:/Windows/Fonts/malgun.ttf")  # 영상 카드 글꼴
    briefing_font_bold: Path = Path("C:/Windows/Fonts/malgunbd.ttf")
    briefing_subtitles: bool = True  # 영상 아래 띠에 낭독 문장 자막
    # 비슷한 작업 사고사례 (산업안전보건공단 SIF 아카이브, scripts/fetch_sif_cases.py로 받음. 공공데이터라 git 추적). 없으면 사례 없이 진행
    briefing_cases_path: Path = ROOT / "Data" / "public" / "sif_cases.jsonl"
    # 교육 기록 보관: 검토 결과(result.json)와 docx는 오래 두고, 용량이 큰 음성·영상·카드는 짧게(필요하면 화면에서 다시 만든다).
    # 안전보건교육 실시 기록은 보존 의무가 있다(3년으로 안내됨 — 사업소 규정에 맞춰 조정).
    briefing_keep_days: int = 1095
    briefing_media_days: int = 7
    # melo: MeloTTS 한국어(로컬 신경망, 전용 환경 .venv-tts 필요 — 없으면 sapi로 대신). sapi: Windows 내장 음성(억양이 기계적)
    tts_engine: str = "melo"
    tts_python: Path = ROOT / ".venv-tts" / "Scripts" / "python.exe"  # MeloTTS 전용 환경의 파이썬 (scripts/setup_tts.ps1)
    tts_device: str = "auto"  # melo: auto(GPU 있으면 GPU) | cpu | cuda
    tts_speed: float = 1.0  # melo 말 빠르기
    tts_voice: str = "Heami"  # sapi: 음성 이름 일부 (Microsoft Heami Desktop = 한국어)
    tts_rate: int = 170  # sapi: 분당 단어 수 (pyttsx3 기본 200은 한국어로 빠르다)
    # typecast: 타입캐스트 클라우드 TTS(api.typecast.ai). 낭독 문장이 외부로 나가고 인터넷이 필요하다 — 사내망 서버에선 못 씀.
    # 키는 .env에만(TYPECAST_API_KEY). 목소리 목록: GET /v1/voices?model=ssfm-v21
    typecast_api_key: str = ""
    typecast_voice_id: str = "tc_68785db8ba9cd7503f27d921"  # Gowoon
    typecast_model: str = "ssfm-v21"
    typecast_emotion: str = "normal"
    typecast_tempo: float = 1.0

    @property
    def chunks_path(self) -> Path:
        return self.using_dir / "chunks.jsonl"

    @property
    def bm25_path(self) -> Path:
        return self.using_dir / "bm25.pkl"

    @property
    def figures_dir(self) -> Path:
        return self.using_dir / "figures"


@lru_cache
def get_settings() -> Settings:
    return Settings()
