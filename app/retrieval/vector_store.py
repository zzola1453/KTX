import uuid

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    FilterSelector,
    MatchAny,
    MatchValue,
    PayloadSchemaType,
    PointStruct,
    VectorParams,
)

from app.config import get_settings
from app.schemas import Chunk

INDEXED_FIELDS = ("doc_id", "doc_type", "org", "section_no", "error_code", "equipment")


def _point_id(chunk_id: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, chunk_id))


def build_filter(conditions: dict[str, str | list[str]] | None) -> Filter | None:
    """값이 목록이면 MatchAny (예: doc_type in [manual, error_code])."""
    if not conditions:
        return None
    return Filter(
        must=[
            FieldCondition(key=k, match=MatchAny(any=v) if isinstance(v, list) else MatchValue(value=v))
            for k, v in conditions.items()
        ]
    )


class VectorStore:
    def __init__(self, client: QdrantClient | None = None, collection: str | None = None):
        s = get_settings()
        self.client = client or QdrantClient(url=s.qdrant_url)
        self.collection = collection or s.qdrant_collection

    def recreate(self, dim: int) -> None:
        if self.client.collection_exists(self.collection):
            self.client.delete_collection(self.collection)
        self.client.create_collection(
            collection_name=self.collection,
            vectors_config=VectorParams(size=dim, distance=Distance.COSINE),
        )
        for field in INDEXED_FIELDS:
            self.client.create_payload_index(self.collection, field, PayloadSchemaType.KEYWORD)

    def upsert(self, chunks: list[Chunk], vectors: list[list[float]], batch_size: int = 128) -> None:
        points = [
            PointStruct(id=_point_id(c.chunk_id), vector=v, payload=c.model_dump())
            for c, v in zip(chunks, vectors, strict=True)
        ]
        for i in range(0, len(points), batch_size):
            self.client.upsert(self.collection, points=points[i : i + batch_size])

    def delete_doc(self, doc_id: str) -> None:
        self.client.delete(self.collection, points_selector=FilterSelector(filter=build_filter({"doc_id": doc_id})))

    def search(
        self, vector: list[float], limit: int, conditions: dict[str, str | list[str]] | None = None
    ) -> list[tuple[Chunk, float]]:
        res = self.client.query_points(
            collection_name=self.collection,
            query=vector,
            query_filter=build_filter(conditions),
            limit=limit,
            with_payload=True,
        )
        return [(Chunk(**p.payload), p.score) for p in res.points]

    def count(self) -> int:
        if not self.client.collection_exists(self.collection):
            return 0
        return self.client.count(self.collection).count
