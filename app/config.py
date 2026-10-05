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
    # 검색 전 LLM이 질문에서 핵심만 뽑아 매뉴얼 용어로 바꾸고 후속 질문 여부를 판정한다 (구어체·후속 질문 대응)
    rewrite_on: bool = True
    # 재작성 프롬프트에 매뉴얼 섹션 제목 목록을 넣어 그 표현을 쓰게 한다 (chunks.jsonl 필요).
    # 끄면 모델이 매뉴얼 용어를 몰라 '뛰어들다→사상 사고'를 못 바꾸고 후속 질문 판정도 흔들렸다 (구어체 Hit@5 0.72 vs 0.84)
    rewrite_vocab: bool = True
    # 원래 질문 검색 결과의 RRF 가중치 (재작성 질의는 1.0). 낮출수록 구어체는 좋아지고 정돈된 질문은 나빠진다.
    # 0.7: golden Hit@1 유지(1.0과 같음), 구어체 Hit@5 0.88→0.92. 0이면 구어체 Hit@1 0.76이지만 golden 0.933→0.867
    rewrite_orig_weight: float = 0.7
    # 고른 근거가 이름만 부른 절차·설비의 설명 섹션을 그래프로 찾아 덧붙인다 (실험. scripts/build_graph.py 필요)
    graph_on: bool = False

    raw_dir: Path = ROOT / "Data" / "raw"
    using_dir: Path = ROOT / "Data" / "using"
    # 질의 확장용 동의어 사전 (없으면 확장 안 함). 형식은 app/retrieval/synonyms.py 참고
    synonyms_path: Path = ROOT / "Data" / "synonyms.json"

    @property
    def chunks_path(self) -> Path:
        return self.using_dir / "chunks.jsonl"

    @property
    def bm25_path(self) -> Path:
        return self.using_dir / "bm25.pkl"

    @property
    def graph_path(self) -> Path:
        return self.using_dir / "graph.json"

    @property
    def figures_dir(self) -> Path:
        return self.using_dir / "figures"


@lru_cache
def get_settings() -> Settings:
    return Settings()
