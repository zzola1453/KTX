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
