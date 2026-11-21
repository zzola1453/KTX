"""옛 한글(.hwp, OLE 복합 문서) 본문 텍스트 추출. 한컴 없이 olefile + zlib로 BodyText 섹션의 문단 텍스트 레코드만 읽는다.

표는 셀마다 문단이 따로 나오므로 셀 내용이 한 줄씩 이어진다. 그림·수식은 빠진다.
"""

import struct
import zlib
from pathlib import Path

PARA_TEXT = 67  # HWPTAG_BEGIN(16) + 51
# 문단 텍스트 안의 제어 문자: 1~31 중 char 컨트롤(1칸)과 inline/extended 컨트롤(8칸=16바이트)
_CHAR_CTRL = {0, 10, 13, 24, 25, 26, 27, 28, 29, 30, 31}


def _para_text(data: bytes) -> str:
    out, i = [], 0
    n = len(data) // 2
    while i < n:
        c = struct.unpack_from("<H", data, i * 2)[0]
        if c < 32:
            if c in (10, 13):
                out.append("\n")
            elif c == 9:
                out.append("\t")
            i += 1 if c in _CHAR_CTRL else 8
            continue
        out.append(chr(c))
        i += 1
    return "".join(out)


def hwp_paragraphs(path: Path) -> list[str]:
    import olefile

    ole = olefile.OleFileIO(str(path))
    try:
        header = ole.openstream("FileHeader").read()
        compressed = bool(header[36] & 1)
        sections = sorted(
            (e for e in ole.listdir() if len(e) == 2 and e[0] == "BodyText"),
            key=lambda e: int(e[1].replace("Section", "")),
        )
        paras: list[str] = []
        for entry in sections:
            raw = ole.openstream(entry).read()
            if compressed:
                raw = zlib.decompress(raw, -15)
            pos = 0
            while pos + 4 <= len(raw):
                head = struct.unpack_from("<I", raw, pos)[0]
                tag, size = head & 0x3FF, (head >> 20) & 0xFFF
                pos += 4
                if size == 0xFFF:
                    size = struct.unpack_from("<I", raw, pos)[0]
                    pos += 4
                if tag == PARA_TEXT:
                    t = _para_text(raw[pos: pos + size]).strip()
                    if t:
                        paras.append(t)
                pos += size
        return paras
    finally:
        ole.close()


def hwp_text(path: Path) -> str:
    return "\n".join(hwp_paragraphs(path))
