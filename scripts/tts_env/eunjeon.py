"""g2pkk가 Windows에서 찾는 eunjeon(C++ 빌드 필요)을 mecab-python3 + mecab-ko-dic(미리 빌드된 wheel)로 대신한다."""
from pathlib import Path

import MeCab
import mecab_ko_dic

_RC = Path(__file__).with_name("eunjeon_mecabrc")  # 빈 설정 파일 (mecab-ko-dic에 mecabrc가 없음)


class Mecab:
    def __init__(self, *a, **k):
        self._t = MeCab.Tagger(f'-r "{_RC}" -d "{mecab_ko_dic.dictionary_path}"')

    def pos(self, text, *a, **k):
        out = []
        for line in self._t.parse(text).splitlines():
            if line == "EOS" or "\t" not in line:
                continue
            surface, feat = line.split("\t", 1)
            out.append((surface, feat.split(",")[0]))
        return out
