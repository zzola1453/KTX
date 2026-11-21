"""주의작업 슬라이드 영상: 카드 이미지(Pillow) + 카드별 음성(TTS) → ffmpeg(imageio-ffmpeg 번들)로 mp4.

영상 생성 AI 없이 만든다(사내망·8~16GB GPU). 자막은 카드 글자로 넣어 소리 없이 틀어도 내용이 보인다.
"""

import logging
import subprocess
from pathlib import Path

from app.config import get_settings

log = logging.getLogger(__name__)

W, H = 1280, 720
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


def card(path: Path, tag: str, title: str, body: list[str], footer: str = MOTTO, warn: bool = False,
         image: Path | None = None) -> Path:
    """tag: 왼쪽 위 작은 표시(예: '체크포인트 1 · 공통-5'), title: 큰 글자, body: 글머리 줄들, image: 오른쪽 삽화(app/briefing/illust)."""
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (W, H), WARN_BG if warn else WHITE)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 96], fill=NAVY)
    d.text((48, 30), tag, font=_font(30, True), fill=WHITE)
    text_w = W - 96
    if image and Path(image).exists():
        pic = Image.open(image).convert("RGB")
        pic.thumbnail((IMG_SIZE, IMG_SIZE))
        x0, y0 = W - 40 - pic.width, 96 + (H - 96 - 64 - pic.height) // 2
        img.paste(pic, (x0, y0))
        d.rectangle([x0 - 1, y0 - 1, x0 + pic.width, y0 + pic.height], outline="#D0D5DD", width=2)
        text_w = x0 - 48 - 32
    y = 130
    for line in wrap(d, title, _font(52, True), text_w)[:3]:
        d.text((48, y), line, font=_font(52, True), fill=ACCENT if warn else INK)
        y += 68
    y += 16
    f = _font(34)
    for item in body:
        lines = wrap(d, item, f, text_w - 44)
        if y + 46 * len(lines) > H - 90:
            break
        d.ellipse([52, y + 14, 66, y + 28], fill=NAVY)
        for line in lines:
            d.text((86, y), line, font=f, fill=INK)
            y += 46
        y += 10
    d.rectangle([0, H - 64, W, H], fill=NAVY)
    d.text((48, H - 50), footer, font=_font(28, True), fill=WHITE)
    img.save(path)
    return path


def ffmpeg_exe() -> str:
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def _run(args: list[str]) -> None:
    r = subprocess.run([ffmpeg_exe(), "-y", "-loglevel", "error", *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg 실패: {r.stderr[-500:]}")


def make_video(slides: list[tuple[Path, Path, float]], out: Path, pad: float = 0.8) -> Path:
    """slides: (카드 png, 음성 wav, 음성 길이초). 카드마다 음성 길이+pad초 구간을 만들고 이어 붙인다."""
    parts = []
    for i, (png, wav, sec) in enumerate(slides):
        seg = out.parent / f"_seg{i:02d}.mp4"
        _run([
            "-loop", "1", "-framerate", "2", "-i", str(png), "-i", str(wav),
            "-af", f"apad=pad_dur={pad}", "-t", f"{sec + pad:.2f}",
            "-c:v", "libx264", "-tune", "stillimage", "-pix_fmt", "yuv420p", "-r", "24",
            "-c:a", "aac", "-b:a", "128k", "-ar", "44100", str(seg),
        ])
        parts.append(seg)
    listing = out.parent / "_segments.txt"
    listing.write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
    _run(["-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", "-movflags", "+faststart", str(out)])
    for p in [*parts, listing]:
        p.unlink(missing_ok=True)
    return out
