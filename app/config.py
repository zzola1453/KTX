from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    ollama_url: str = "http://localhost:11434"
    llm_model: str = "qwen2.5:14b"
    embed_model: str = "bge-m3"
    llm_temperature: float = 0.1
    llm_num_ctx: int = 8192

    qdrant_url: str = "http://localhost:6333"
    qdrant_collection: str = "manuals"

    retrieve_top_k: int = 20
    final_top_k: int = 5
    rrf_k: int = 60
    rerank_on: bool = False
    rerank_model: str = "BAAI/bge-reranker-v2-m3"
    select_on: bool = True  # 답변 전 LLM 근거 선택 단계 (섹션 혼동 방지)

    raw_dir: Path = ROOT / "Data" / "raw"
    using_dir: Path = ROOT / "Data" / "using"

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
