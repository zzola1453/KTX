"""주의작업 슬라이드 영상: 카드 이미지(Pillow) + 카드별 음성(TTS) → ffmpeg(imageio-ffmpeg 번들)로 mp4.

영상 생성 AI 없이 만든다(사내망·8~16GB GPU). 카드 글자에 더해, 아래 띠에 지금 읽는 문장을 자막으로 박는다
(문장 조각마다 음성을 따로 만들어 길이를 재므로 자막과 소리가 맞는다). 소리 없이 틀어도 내용이 보인다.
"""

import logging
import re
import subprocess
from pathlib import Path

from app.config import get_settings

log = logging.getLogger(__name__)

W, H = 1280, 720  # 카드 배치 기준 크기. 1080p는 같은 배치를 1.5배로 그린다(작게 그려 키우면 글자가 흐려짐)
RESOLUTIONS = {"720p": 1.0, "1080p": 1.5}


def scale_for(res: str) -> float:
    return RESOLUTIONS.get(res, 1.0)
NAVY, WHITE, INK, MUTED, ACCENT, WARN_BG = "#1F3A5F", "#FFFFFF", "#1E2430", "#5B6575", "#D9480F", "#FFF4E6"
MOTTO = "안전하지 않으면 작업하지 않는다"


def _font(size: int, bold: bool = False):
    from PIL import ImageFont

    s = get_settings()
    path = s.briefing_font_bold if bold else s.briefing_font
    try:
        return ImageFont.truetype(str(path), size)
    except OSError:
        return ImageFont.load_default(size)


def wrap(draw, text: str, font, width: int) -> list[str]:
    """글자 단위 줄바꿈(한국어는 어절이 길어 단어 단위로는 넘친다). 공백 위치에서 끊을 수 있으면 공백에서."""
    lines: list[str] = []
    for para in text.splitlines() or [""]:
        cur = ""
        for ch in para:
            if draw.textlength(cur + ch, font=font) <= width:
                cur += ch
                continue
            cut = cur.rfind(" ")
            if cut > len(cur) * 0.6:
                lines.append(cur[:cut])
                cur = cur[cut + 1:] + ch
            else:
                lines.append(cur)
                cur = ch
        lines.append(cur)
    return lines


IMG_SIZE = 460  # 삽화 한 변 (오른쪽에 둔다)
CAP_H = 124  # 자막 띠 높이 (2줄)
CAP_SIZE = 34
CAP_LINES = 2


def caption_chunks(text: str) -> list[str]:
    """낭독 대본을 자막 단위로 나눈다: 문장마다, 문장이 자막 띠 2줄을 넘으면 쉼표·띄어쓰기에서 더 나눈다.
    조각마다 따로 음성을 만들어 자막과 소리가 정확히 맞는다."""
    from PIL import Image, ImageDraw

    d = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    f = _font(CAP_SIZE, True)
    fits = lambda s: len(wrap(d, s, f, W - 96)) <= CAP_LINES  # noqa: E731
    out: list[str] = []
    for sent in re.split(r"(?<=[.!?])\s+|\n+", text):
        sent = sent.strip()
        if not sent:
            continue
        if fits(sent):
            out.append(sent)
            continue
        cur = ""
        for piece in re.split(r"(?<=,)\s+|\s+", sent):  # 쉼표 뒤를 먼저, 안 되면 어절 단위로 채운다
            cand = f"{cur} {piece}".strip()
            if cur and not fits(cand):
                out.append(cur)
                cur = piece
            else:
                cur = cand
        if cur:
            out.append(cur)
    return out


def card(path: Path, tag: str, title: str, body: list[str], footer: str = MOTTO, warn: bool = False,
         image: Path | None = None, caption: str | None = None, small: bool = False, scale: float = 1.0) -> Path:
    """tag: 왼쪽 위 작은 표시(예: '체크포인트 1 · 공통-5'), title: 큰 글자, body: 글머리 줄들, image: 오른쪽 삽화(app/briefing/illust).
    caption이 있으면 아래 띠에 표어 대신 자막(지금 읽는 문장)을 넣는다. small: 본문이 긴 카드(계획서 작업순서)는 글자를 줄인다.
    scale: 1.0 = 1280×720, 1.5 = 1920×1080. 좌표·글자 크기를 모두 같은 비율로 키워 배치(줄바꿈 위치)가 해상도와 상관없이 같다.
    아래 숫자는 모두 1280×720 기준이고 z()로 키운다."""
    from PIL import Image, ImageDraw

    def z(n: float) -> int:
        return round(n * scale)

    w, h = z(W), z(H)
    bottom = CAP_H if caption is not None else 64
    img = Image.new("RGB", (w, h), WARN_BG if warn else WHITE)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, w, z(96)], fill=NAVY)
    d.text((z(48), z(30)), tag, font=_font(z(30), True), fill=WHITE)
    text_w = W - 96
    if image and Path(image).exists():
        pic = Image.open(image).convert("RGB")
        pic.thumbnail((z(IMG_SIZE), z(min(IMG_SIZE, H - 96 - bottom - 24))))
        x0, y0 = w - z(40) - pic.width, z(96) + (z(H - 96 - bottom) - pic.height) // 2
        img.paste(pic, (x0, y0))
        d.rectangle([x0 - 1, y0 - 1, x0 + pic.width, y0 + pic.height], outline="#D0D5DD", width=z(2))
        text_w = x0 / scale - 48 - 32
    y = 130
    tf = _font(z(52), True)
    for line in wrap(d, title, tf, z(text_w))[:3]:
        d.text((z(48), z(y)), line, font=tf, fill=ACCENT if warn else INK)
        y += 68
    y += 16
    size = 27 if small else 34
    f, lh = _font(z(size)), round(size * 1.35)
    for item in body:
        lines = wrap(d, item, f, z(text_w - 44))
        if y + lh * len(lines) > H - bottom - 26:
            break
        dot = (lh - 14) // 2
        d.ellipse([z(52), z(y + dot), z(66), z(y + dot + 14)], fill=NAVY)
        for line in lines:
            d.text((z(86), z(y)), line, font=f, fill=INK)
            y += lh
        y += 8 if small else 10
    if caption is None:
        d.rectangle([0, h - z(64), w, h], fill=NAVY)
        d.text((z(48), h - z(50)), footer, font=_font(z(28), True), fill=WHITE)
    else:
        d.rectangle([0, h - z(CAP_H), w, h], fill="#111827")
        cf = _font(z(CAP_SIZE), True)
        lines = wrap(d, caption, cf, z(W - 96))[:CAP_LINES]
        y = H - CAP_H + (CAP_H - 46 * len(lines)) // 2
        for line in lines:
            d.text(((w - d.textlength(line, font=cf)) / 2, z(y)), line, font=cf, fill="#FFE066")
            y += 46
    img.save(path)
    return path


def ffmpeg_exe() -> str:
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def _run(args: list[str]) -> None:
    # text=True는 Windows에서 cp949로 읽어, 오류 문구에 한글 경로가 있으면 디코딩이 깨져 진짜 오류 대신 TypeError가 났다
    r = subprocess.run([ffmpeg_exe(), "-y", "-loglevel", "error", *args], capture_output=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg 실패: {r.stderr[-500:]}")


def make_video(frames: list[tuple[Path, float]], audio: Path, out: Path) -> Path:
    """frames: (카드 png, 보여 줄 초) 순서대로, audio: 전체 음성. 그림 목록과 음성을 한 번에 인코딩한다
    (구간 mp4를 이어 붙이면 AAC 경계마다 틈이 생겨 자막 조각이 많을수록 소리가 튄다)."""
    listing = out.parent / "_frames.txt"
    lines = [f"file '{png.name}'\nduration {sec:.3f}\n" for png, sec in frames]
    lines.append(f"file '{frames[-1][0].name}'\n")  # concat 형식: 마지막 그림의 duration이 먹으려면 한 번 더
    listing.write_text("".join(lines), encoding="utf-8")
    _run([
        "-f", "concat", "-safe", "0", "-i", str(listing), "-i", str(audio),
        # bt709: RGB→YUV 변환 행렬을 지정하지 않으면 bt601로 바뀌는데 브라우저·TV는 HD 영상을 bt709로 읽어 남색·주황이 틀어진다.
        # crf 18: 기본 23보다 글자 가장자리가 덜 뭉개진다(정지 카드라 1분에 약 1.4MB). 18 아래는 yuv420p 색 해상도가 상한이라 효과 없음
        # 출력 옵션 -color_primaries/-color_trc는 concat 입력에서 무시돼(unknown) setparams로 프레임에 직접 단다
        "-vf", "fps=24,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,"
               "setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709",
        "-c:v", "libx264", "-tune", "stillimage", "-crf", "18",
        "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-shortest", "-movflags", "+faststart", str(out),
    ])
    listing.unlink(missing_ok=True)
    return out


def _ts(sec: float) -> str:
    ms = round(sec * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def write_srt(cues: list[tuple[float, float, str]], out: Path) -> Path:
    """(시작초, 끝초, 문장) → SRT. 유튜브·사내 플레이어에 따로 올릴 때 쓴다(영상에는 이미 글자로 박혀 있음)."""
    out.write_text("".join(f"{i}\n{_ts(a)} --> {_ts(b)}\n{t}\n\n" for i, (a, b, t) in enumerate(cues, 1)), encoding="utf-8")
    return out
