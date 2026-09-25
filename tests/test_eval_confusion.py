"""섹션 혼동 채점 규칙 (must 동의어 허용)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from eval_confusion import judge  # noqa: E402

IT = {"gold": ["1.1"], "must": ["바깥|밖", "정차"], "forbid": ["금지어"]}


def test_must_동의어_중_하나만_있으면_통과():
    assert judge(IT, "터널 밖으로 운전 후 정차", [])["must"]
    assert judge(IT, "터널 바깥까지 운전 후 정차", [])["must"]


def test_must_항목이_하나라도_없으면_실패():
    assert not judge(IT, "터널 밖으로 운전", [])["must"]
