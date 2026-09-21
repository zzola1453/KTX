"""Cross-encoder 재순위화 (선택). RERANK_ON=true 일 때만 로드한다.

`pip install -e .[rerank]` 로 sentence-transformers 설치 필요. 첫 실행 시 HuggingFace에서 모델을 받는다.
"""

from app.schemas import Chunk


class Reranker:
    def __init__(self, model_name: str):
        from sentence_transformers import CrossEncoder

        self.model = CrossEncoder(model_name, max_length=512)

    def rerank(self, query: str, candidates: list[tuple[Chunk, float]]) -> list[tuple[Chunk, float]]:
        if not candidates:
            return []
        scores = self.model.predict([(query, c.embed_text()) for c, _ in candidates])
        return sorted(
            ((c, float(s)) for (c, _), s in zip(candidates, scores, strict=True)),
            key=lambda x: x[1],
            reverse=True,
        )
