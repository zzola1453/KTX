"""질의 확장용 동의어 사전.

사용자가 쓰는 말("강풍")과 매뉴얼 용어("폭풍우")가 다르면 BM25가 정답 섹션을 못 찾는다.
질의 시점에만 확장하므로 사전을 고쳐도 재색인이 필요 없다 (서버 재시작 또는 reset_service()면 반영).

사전 형식 (Data/synonyms.json):
  {"강풍": ["폭풍우", "풍속"], "불/NNG": ["화재"], "스크린도어": ["승강장 안전문"]}
  - 키 "형태소/품사"는 그 품사일 때만 확장한다. "강풍이 불 때"의 불(불다, VV)이 화재로 번지지 않게 한다.
    용언은 어간으로 적는다 ("치였다" → "치이/VV").
  - 품사 없는 키는 형태소로 나눈 뒤 질문에 그 형태소들이 연달아 나오면 매칭된다 (품사 무관).
    "스크린도어"는 스크린+도어로 나뉘므로 "스크린 도어"라고 띄어 써도 걸린다. 뜻이 하나뿐인 말에만 쓴다.
  - 값은 매뉴얼에 나오는 표현. 색인과 같은 tokenize를 거쳐 토큰이 된다.
  - "_"로 시작하는 키는 설명용으로 무시한다.
"""

import json
import logging
from pathlib import Path

from app.retrieval.bm25 import _kiwi, tokenize

log = logging.getLogger(__name__)


class Synonyms:
    def __init__(self, table: dict[str, list[str]] | None = None):
        self.tagged: dict[tuple[str, str], list[str]] = {}
        self.phrases: dict[tuple[str, ...], list[str]] = {}
        for key, values in (table or {}).items():
            if key.startswith("_"):
                continue
            toks = [tok for v in values for tok in tokenize(v)]
            form, sep, tag = key.rpartition("/")
            if sep and tag.isupper():
                self.tagged[(form, tag)] = toks
            else:
                forms = tuple(t.form for t in _kiwi().tokenize(key))
                if forms:
                    self.phrases[forms] = toks

    @classmethod
    def load(cls, path: Path) -> "Synonyms":
        if not path.exists():
            return cls()
        try:
            return cls(json.loads(path.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, TypeError, AttributeError) as e:
            # 사전 오타로 서비스 전체가 멈추지 않게 한다 (확장 없이 검색은 동작)
            log.warning("동의어 사전을 읽지 못해 무시합니다 (%s): %s", path, e)
            return cls()

    def expand(self, query: str, tokens: list[str]) -> list[str]:
        """query에서 찾은 동의어 토큰을 tokens 뒤에 덧붙인다 (이미 있는 토큰은 중복으로 가중하지 않음)."""
        if not self.tagged and not self.phrases:
            return tokens
        morphs = _kiwi().tokenize(query)
        forms = [t.form for t in morphs]
        extra = [tok for t in morphs for tok in self.tagged.get((t.form, t.tag), [])]
        for key, toks in self.phrases.items():
            n = len(key)
            if any(tuple(forms[i : i + n]) == key for i in range(len(forms) - n + 1)):
                extra += toks
        out = list(tokens)
        seen = set(tokens)
        for tok in extra:
            if tok not in seen:
                seen.add(tok)
                out.append(tok)
        return out
