"""위험성평가 코드별 브리핑 삽화 후보를 로컬 SDXL로 만든다. 이미지 전용 환경(.venv-img)에서 실행한다.

    .venv-img\\Scripts\\python scripts\\make_illustrations.py                 # 모든 코드, 코드당 4장
    .venv-img\\Scripts\\python scripts\\make_illustrations.py 공통-5 건축-1 -n 6  # 일부 코드만
    .venv-img\\Scripts\\python scripts\\make_illustrations.py --work             # 작업 단계 그림(app/briefing/step_illust.json, 단계-N)

후보는 Data/using/illust_candidates/<코드>/<n>.png (git 미추적). 사람이 /briefing/illust 화면에서 고르면
app/briefing/illust/<코드>.jpg로 저장되고 영상 카드에 붙는다. 그림은 매번 생성하지 않는다 — 틀린 안전 자세가
교육 자료에 나가지 않게 사람이 한 번 확인한 그림만 쓴다.

프롬프트는 scripts/illust_prompts.json (SDXL이 한국어를 못 알아들어 영어 장면 설명). 그림 속 글자는 깨지므로 넣지 않는다.
모델: stabilityai/stable-diffusion-xl-base-1.0 (CreativeML Open RAIL++-M, 상업적 사용 가능). 이 PC(16GB)에서 장당 약 5~10초.
이 스크립트는 app 패키지를 import하지 않는다(전용 환경에 서버 의존성이 없음).
"""

import argparse
import json
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROMPTS = Path(__file__).with_name("illust_prompts.json")
STEPS = ROOT / "app" / "briefing" / "step_illust.json"  # 영상 '오늘 작업 순서' 카드용
OUT = ROOT / "Data" / "using" / "illust_candidates"
MODEL = "stabilityai/stable-diffusion-xl-base-1.0"
OLLAMA = "http://127.0.0.1:11434"


def free_ollama_gpu() -> None:
    """Ollama가 GPU에 올려 둔 모델(keep_alive 24h)을 내린다. 같이 올리면 16GB가 모자라 느려진다."""
    try:
        with urllib.request.urlopen(f"{OLLAMA}/api/ps", timeout=3) as r:
            models = [m["name"] for m in json.load(r).get("models", [])]
        for name in models:
            req = urllib.request.Request(f"{OLLAMA}/api/generate", data=json.dumps({"model": name, "keep_alive": 0}).encode(),
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=30).read()
            print(f"Ollama 모델 내림: {name}")
    except OSError:
        pass  # Ollama가 없으면 그냥 진행


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("codes", nargs="*", help="만들 코드 (없으면 전부)")
    ap.add_argument("-n", type=int, default=4, help="코드당 후보 수")
    ap.add_argument("--steps", type=int, default=30)
    ap.add_argument("--size", type=int, default=1024)
    ap.add_argument("--seed", type=int, default=0, help="시작 시드 (다시 만들 때 바꾸면 다른 그림)")
    ap.add_argument("--work", action="store_true", help="위험성평가 코드 대신 작업 단계 그림(단계-N)을 만든다")
    args = ap.parse_args()

    spec = json.loads(PROMPTS.read_text(encoding="utf-8"))
    style, negative = spec.pop("_style"), spec.pop("_negative")
    if args.work:  # 그림체·금지어는 코드 삽화와 같게
        spec = {x["id"]: x["prompt"] for x in json.loads(STEPS.read_text(encoding="utf-8"))["items"]}
    codes = args.codes or list(spec)
    missing = [c for c in codes if c not in spec]
    if missing:
        raise SystemExit(f"프롬프트가 없는 코드: {missing}")

    free_ollama_gpu()
    import torch
    from diffusers import StableDiffusionXLPipeline

    pipe = StableDiffusionXLPipeline.from_pretrained(MODEL, torch_dtype=torch.float16, variant="fp16", use_safetensors=True)
    pipe.to("cuda" if torch.cuda.is_available() else "cpu")
    pipe.set_progress_bar_config(disable=True)

    t_all = time.perf_counter()
    for code in codes:
        d = OUT / code
        d.mkdir(parents=True, exist_ok=True)
        t0 = time.perf_counter()
        for k in range(args.n):
            g = torch.Generator(device=pipe.device).manual_seed(args.seed + k)
            img = pipe(prompt=f"{spec[code]}, {style}", negative_prompt=negative, num_inference_steps=args.steps,
                       guidance_scale=7.0, width=args.size, height=args.size, generator=g).images[0]
            img.save(d / f"{args.seed + k + 1}.png")
        print(f"{code}: {args.n}장 {time.perf_counter() - t0:.1f}s", flush=True)
    print(f"전체 {len(codes)}개 코드 {time.perf_counter() - t_all:.0f}s → {OUT}")


if __name__ == "__main__":
    main()
