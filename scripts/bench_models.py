"""모델 가성비 비교. 여러 LLM을 같은 조건(근거 선택 ON)으로 돌려 품질·지연·VRAM을 한 표로 모은다.

  python scripts/bench_models.py --models qwen2.5:14b,qwen3.5:9b [--repeat 2] [--skip-existing]

모델마다: 다른 모델 내리기 → 콜드 적재 시간 → 워밍업 1회 → 50문항 생성 평가(eval.py) → VRAM 측정
→ 섹션 혼동 평가(eval_confusion.py). 모델별 결과는 eval/results/bench/<모델>.json에 저장해 중단 후 이어서 돌릴 수 있고,
전체 비교표는 eval/results/bench_<stamp>.json/.md로 저장한다.

판정: 품질 게이트를 통과한 모델 중 VRAM·지연이 다른 모델에 모두 밀리지 않는 것(파레토)을 남기고,
그중 VRAM이 가장 작은(같으면 지연이 짧은) 모델을 추천한다.
"""

import argparse
import json
import statistics
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.stdout.reconfigure(encoding="utf-8")

import httpx  # noqa: E402
from ollama import Client  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.deps import build_service  # noqa: E402
from eval import eval_generation, load  # noqa: E402
from eval_confusion import run_confusion  # noqa: E402

GATE = {  # 기준선 qwen2.5:14b (0.929 / 0.978 / 1.0) 대비 허용 범위
    "confusion_pass": 0.857,  # 14문항 기준 2문항 이내 손실
    "citation_acc": 0.93,
    "refusal_rate": 1.0,
    "parse_fail_rate": 0.05,
}
WARMUP_Q = "열차 화재 시 기관사 조치는?"
GB = 1024**3


def unload_all(client: Client, keep: set[str]) -> None:
    for m in client.ps().models:
        if m.model not in keep:
            client.generate(model=m.model, prompt="", keep_alive=0)


def cold_load(client: Client, model: str) -> float:
    # num_ctx가 다르면 첫 질의에서 재적재되므로 LLM과 같은 값으로 올린다
    t0 = time.perf_counter()
    client.generate(model=model, prompt="", keep_alive="30m", options={"num_ctx": get_settings().llm_num_ctx})
    return round(time.perf_counter() - t0, 2)


def vram_snapshot(client: Client, model: str) -> dict:
    snap = {}
    for m in client.ps().models:
        key = "llm" if m.model == model else m.model
        snap[key] = {"size_gb": round(m.size / GB, 2), "size_vram_gb": round(m.size_vram / GB, 2)}
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10).stdout
        snap["nvidia_smi_used_mib"] = int(out.split()[0])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        snap["nvidia_smi_used_mib"] = None
    return snap


def pct(values: list[float], q: float) -> float:
    v = sorted(values)
    return round(v[min(len(v) - 1, int(q * len(v)))], 2)


def bench_one(model: str, golden: list[dict], confusion: list[dict], repeat: int, client: Client) -> dict:
    embed = get_settings().embed_model
    unload_all(client, keep={embed, f"{embed}:latest"})
    load_s = cold_load(client, model)
    svc = build_service(model=model, select=True)
    svc.answer(WARMUP_Q)  # 임베딩 모델 적재 + 캐시 워밍업
    svc.llm.stats = dict.fromkeys(svc.llm.stats, 0)
    svc.selector.stats = dict.fromkeys(svc.selector.stats, 0)

    gen = eval_generation(golden, svc)
    vram = vram_snapshot(client, model)
    conf_rows, conf = run_confusion(confusion, svc, repeat)

    llm, sel = svc.llm.stats, svc.selector.stats
    lat = [r["latency_s"] for r in gen["rows"]] + [r["latency_s"] for r in conf_rows]
    llm_vram = vram.get("llm", {})
    return {
        "model": model,
        "date": datetime.now().isoformat(timespec="seconds"),
        "quality": {
            "answered_rate": gen["answered_rate(answerable)"],
            "refusal_rate": gen["refusal_rate(out_of_scope)"],
            "citation_acc": gen["citation_acc"],
            "keyword_recall": gen["keyword_recall"],
            "confusion_pass": conf["all"]["pass_rate"],
            "confusion_holdout": conf["holdout"]["pass_rate"],
            "confusion_cite_precise": conf["all"]["cite_precise"],
            "parse_fail_rate": round(sel["parse_fail"] / sel["calls"], 3) if sel["calls"] else None,
        },
        "cost": {
            "llm_vram_gb": llm_vram.get("size_vram_gb"),
            "llm_size_gb": llm_vram.get("size_gb"),
            "gpu_offload_full": bool(llm_vram) and llm_vram["size_vram_gb"] >= llm_vram["size_gb"],
            "latency_median_s": round(statistics.median(lat), 2),
            "latency_p90_s": pct(lat, 0.9),
            "gen_tok_per_s": round(llm["eval_count"] / llm["eval_duration"] * 1e9, 1) if llm["eval_duration"] else None,
            "cold_load_s": load_s,
        },
        "vram": vram,
        "llm_stats": llm,
        "select_stats": sel,
        "generation_rows": gen["rows"],
        "confusion_rows": conf_rows,
    }


def passes_gate(r: dict) -> list[str]:
    q = r["quality"]
    fails = [k for k in ("confusion_pass", "citation_acc", "refusal_rate") if (q[k] or 0) < GATE[k]]
    if (q["parse_fail_rate"] or 0) > GATE["parse_fail_rate"]:
        fails.append("parse_fail_rate")
    if not r["cost"]["gpu_offload_full"]:
        fails.append("gpu_offload")
    return fails


def pareto(results: list[dict]) -> list[dict]:
    def cost(r):
        return r["cost"]["llm_vram_gb"], r["cost"]["latency_median_s"]

    front = []
    for r in results:
        dominated = any(all(a <= b for a, b in zip(cost(o), cost(r))) and cost(o) != cost(r) for o in results)
        if not dominated:
            front.append(r)
    return sorted(front, key=cost)


def to_markdown(results: list[dict], ollama_version: str, recommended: str | None) -> str:
    lines = [
        f"# 모델 가성비 비교 {datetime.now().isoformat(timespec='seconds')}", "",
        f"- Ollama {ollama_version}, 근거 선택 ON, 생성 50문항 + 섹션 혼동 문항×반복",
        "- 품질 게이트: " + ", ".join(f"{k} {'≤' if k == 'parse_fail_rate' else '≥'} {v}" for k, v in GATE.items())
        + ", 100% GPU 적재",
        f"- **추천: {recommended or '게이트 통과 모델 없음'}**", "",
        "| 모델 | 혼동 통과 | holdout | 인용 정확도 | 거절률 | 답변률 | 키워드 | parse_fail | LLM VRAM(GB) | 지연 중앙/p90(s) | tok/s | 적재(s) | 판정 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in sorted(results, key=lambda r: r["cost"]["llm_vram_gb"] or 0):
        q, c = r["quality"], r["cost"]
        verdict = "✅" if not r["gate_fail"] else "❌ " + ", ".join(r["gate_fail"])
        if r.get("pareto"):
            verdict += " · 파레토"
        lines.append(
            f"| `{r['model']}` | {q['confusion_pass']} | {q['confusion_holdout']} | {q['citation_acc']} | "
            f"{q['refusal_rate']} | {q['answered_rate']} | {q['keyword_recall']} | {q['parse_fail_rate']} | "
            f"{c['llm_vram_gb']} | {c['latency_median_s']} / {c['latency_p90_s']} | {c['gen_tok_per_s']} | "
            f"{c['cold_load_s']} | {verdict} |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", required=True, help="쉼표로 구분한 Ollama 모델 태그")
    ap.add_argument("--repeat", type=int, default=2, help="섹션 혼동 문항 반복 횟수")
    ap.add_argument("--skip-existing", action="store_true", help="eval/results/bench/에 결과가 있는 모델은 다시 돌리지 않음")
    args = ap.parse_args()

    url = get_settings().ollama_url
    client = Client(host=url, timeout=600)
    golden = load(ROOT / "eval" / "qa_golden.jsonl")
    confusion = load(ROOT / "eval" / "qa_confusion.jsonl")
    per_model = ROOT / "eval" / "results" / "bench"
    per_model.mkdir(parents=True, exist_ok=True)
    ollama_version = httpx.get(f"{url}/api/version").json().get("version", "?")

    results = []
    for model in [m.strip() for m in args.models.split(",") if m.strip()]:
        path = per_model / f"{model.replace(':', '_').replace('/', '_')}.json"
        if args.skip_existing and path.exists():
            print(f"== {model}: 기존 결과 사용 ({path.name})")
            results.append(json.loads(path.read_text(encoding="utf-8")))
            continue
        print(f"== {model}")
        r = bench_one(model, golden, confusion, args.repeat, client)
        r["ollama_version"] = ollama_version
        path.write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps({"quality": r["quality"], "cost": r["cost"]}, ensure_ascii=False))
        results.append(r)

    for r in results:
        r["gate_fail"] = passes_gate(r)
    front = pareto([r for r in results if not r["gate_fail"]])
    for r in front:
        r["pareto"] = True
    recommended = front[0]["model"] if front else None

    out = ROOT / "eval" / "results"
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    summary = [{k: r[k] for k in ("model", "quality", "cost", "gate_fail") if k in r} | {"pareto": r.get("pareto", False)}
               for r in results]
    (out / f"bench_{stamp}.json").write_text(
        json.dumps({"ollama_version": ollama_version, "gate": GATE, "recommended": recommended, "models": summary},
                   ensure_ascii=False, indent=1), encoding="utf-8")
    md = to_markdown(results, ollama_version, recommended)
    (out / f"bench_{stamp}.md").write_text(md, encoding="utf-8")
    print(md)
    print(f"saved -> {out / f'bench_{stamp}.md'}")


if __name__ == "__main__":
    main()
