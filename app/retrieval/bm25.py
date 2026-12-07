import pickle
import re
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from kiwipiepy import Kiwi
from rank_bm25 import BM25Okapi

from app.schemas import Chunk

if TYPE_CHECKING:
    from app.retrieval.synonyms import Synonyms

# 체언·용언 어간·외국어·숫자 등 검색에 의미 있는 형태소만 사용
KEEP_TAGS = ("NNG", "NNP", "NR", "NP", "SL", "SN", "SH", "XR", "VV", "VA")
# 에러코드(CH05, E-12), 영문+숫자 코드, 절 번호(2.3.4)는 통째로도 색인. 하이픈 코드는 뺀 형태(EL-12 → el12)도 넣는다
CODE_RE = re.compile(r"[A-Za-z]+-?\d+[A-Za-z]?|\d+(?:\.\d+)+")


@lru_cache
def _kiwi() -> Kiwi:
    return Kiwi()


# 질문의 한 글자 용언(갈 수 '있'을 때, 단전'되'었는데의 가·있·되)은 매뉴얼 문체(…경우, …시)에 드물어 IDF만 높고
# 뜻은 없다. 질의에서만 빼면 엉뚱한 섹션이 1위로 오르던 문제(h04 '다음 역까지는 갈 수 있을 때')가 사라진다.
# 색인 토큰은 그대로라 재색인 불필요. 전 평가셋 hybrid 지표 하락 없음(golden hit@1 0.889→0.911, 혼동 hit@5 0.929→1.0)


def tokenize(text: str, query: bool = False) -> list[str]:
    tokens = [
        t.form.lower() for t in _kiwi().tokenize(text)
        if t.tag.startswith(KEEP_TAGS) and not (query and t.tag in ("VV", "VA") and len(t.form) == 1)
    ]
    codes = [m.lower() for m in CODE_RE.findall(text)]
    return tokens + codes + [c.replace("-", "") for c in codes if "-" in c]


def matches(chunk: Chunk, conditions: dict[str, str | list[str]] | None) -> bool:
    """Qdrant 필터와 같은 의미: 값이 목록이면 그 중 하나(MatchAny), 아니면 일치."""
    for k, v in (conditions or {}).items():
        got = getattr(chunk, k, None)
        if got not in v if isinstance(v, list) else got != v:
            return False
    return True


class BM25Index:
    def __init__(
        self, chunks: list[Chunk], corpus_tokens: list[list[str]] | None = None, synonyms: "Synonyms | None" = None
    ):
        self.chunks = chunks
        self.synonyms = synonyms  # 질의 확장 (색인 토큰에는 적용하지 않음)
        self.corpus_tokens = corpus_tokens or [tokenize(c.embed_text()) for c in chunks]
        self.bm25 = BM25Okapi(self.corpus_tokens)

    def search(
        self, query: str, limit: int, conditions: dict[str, str | list[str]] | None = None
    ) -> list[tuple[Chunk, float]]:
        q = tokenize(query, query=True)
        if self.synonyms is not None:
            q = self.synonyms.expand(query, q)
        if not q:
            return []
        scores = self.bm25.get_scores(q)
        ranked = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
        out: list[tuple[Chunk, float]] = []
        for i in ranked:
            if scores[i] <= 0:
                break
            c = self.chunks[i]
            if not matches(c, conditions):
                continue
            out.append((c, float(scores[i])))
            if len(out) >= limit:
                break
        return out

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as f:
            pickle.dump({"chunks": [c.model_dump() for c in self.chunks], "tokens": self.corpus_tokens}, f)

    @classmethod
    def load(cls, path: Path) -> "BM25Index":
        with path.open("rb") as f:
            data = pickle.load(f)
        return cls([Chunk(**c) for c in data["chunks"]], data["tokens"])
