# 로컬 모델 사양

이 프로젝트가 쓰는 Ollama 모델의 사양과 실제 자원 사용량. 하드웨어를 바꾸거나 모델을 교체할 때 기준으로 쓴다.

- 측정일: 2026-09-22
- 측정 환경: RTX 4080 SUPER 16GB (16,376 MiB) / RAM 63GB, Ollama 0.24.0 (WSL)
- 출처: 로컬 Ollama API(`/api/tags`, `/api/show`, `/api/ps`) 실측 + [ollama.com/library](https://ollama.com/library) 태그 페이지

---

## 1. 사용 중인 모델

| 용도 | 모델 | 파라미터 | 양자화 | 파일 크기 | 최대 컨텍스트 | 라이선스 | 설정 위치 |
|---|---|---|---|---|---|---|---|
| LLM (기본) | `qwen2.5:14b` | 14.8B | Q4_K_M | 8.99GB | 32,768 | Apache 2.0 | `LLM_MODEL` |
| LLM (후보) | `qwen3.5:9b` | 9.7B | Q4_K_M | 약 6.6GB | 262,144 | Apache 2.0 | `LLM_MODEL` |
| ~~LLM (제외)~~ | `qwen3:14b` | 14.8B | Q4_K_M | 9.28GB | 40,960 | Apache 2.0 | 2026-09-22 후보 제외 (근거 선택 포함 시 섹션 혼동 증가) |
| 임베딩 | `bge-m3` | 567M | F16 | 1.16GB | 8,192 | MIT | `EMBED_MODEL` |
| 재순위화 (선택) | `BAAI/bge-reranker-v2-m3` | — | — | — | — | — | `RERANK_MODEL`, Ollama가 아닌 sentence-transformers로 로드. 평가에서는 미사용 |

구조 정보 (`/api/show`):

| 모델 | 레이어 | 은닉 차원 | 어텐션 헤드 (KV 헤드) | 기능 |
|---|---|---|---|---|
| `qwen2.5:14b` | 48 | 5120 | 40 (8) | completion, tools |
| `qwen3.5:9b` | 32 (+비전 27) | — | — | completion, vision, tools, thinking |
| `qwen3:14b` (제외) | 40 | 5120 | 40 (8) | completion, tools, thinking |
| `bge-m3` | 24 | 1024 (= 임베딩 차원) | 16 | embedding |

`qwen3.5:9b`, `qwen3:14b`는 thinking 모델이라 `app/generation/llm.py`가 `think=False`로 추론 토큰 출력을 끈다(`qwen3`로 시작하는 이름 규칙).

## 2. 프로젝트 설정에서의 실측 자원 사용량

프로젝트 설정(`num_ctx=8192`, `temperature=0.1`, `app/config.py`)으로 LLM과 `bge-m3`를 함께 올린 상태를 측정했다.

| 조합 | LLM 적재 크기 | bge-m3 적재 크기 | GPU 적재율 | GPU 전체 사용량 (nvidia-smi) | 생성 속도 |
|---|---|---|---|---|---|
| `qwen2.5:14b` + `bge-m3` | 10.86GB | 1.21GB | 100% GPU | 12,591 MiB / 16,376 MiB | 약 66 tok/s |
| `qwen3.5:9b` + `bge-m3` | 8.82GB | 1.21GB | 100% GPU | — | 미측정 |
| `qwen3:14b` + `bge-m3` (제외) | 10.81GB | 1.21GB | 100% GPU | 12,414 MiB / 16,376 MiB | 약 67 tok/s |

- 파일 크기(9GB)보다 적재 크기(10.9GB)가 큰 것은 **KV 캐시**(컨텍스트 8192 토큰분) 때문이다. `num_ctx`를 늘리면 이 값이 비례해서 커진다.
- 16GB 카드 기준 여유는 약 3.7GB다. 14b를 쓰면서 `num_ctx`를 32K까지 올리면 부족해질 수 있다.
- 두 LLM은 동시에 올리지 않는다. 평가 스크립트로 모델을 바꿔 가며 돌리면 Ollama가 교체 적재한다.

적재 상태 확인: `curl localhost:11434/api/ps` (WSL 안에서는 `ollama ps`). `size_vram`이 `size`보다 작으면 일부 레이어가 CPU로 넘어간 상태라 응답이 크게 느려진다.

## 3. 사양이 낮은 환경에서의 대안

파일 크기는 ollama.com 태그 페이지 기준이다. **필요 VRAM은 추정치**다(파일 크기 + KV 캐시 + `bge-m3` 1.2GB, `num_ctx=8192` 가정). 실제로 쓰기 전에 해당 환경에서 `/api/ps`로 확인한다.

### qwen2.5 (현재 기본 계열)

| 태그 | 파일 크기 | 필요 VRAM 추정 | 해당 GPU 예시 | 비고 |
|---|---|---|---|---|
| `qwen2.5:32b` | 20GB | 약 23GB 이상 | 24GB (RTX 4090/3090) | 품질 향상 기대, 미평가 |
| `qwen2.5:14b-instruct-q8_0` | 16GB | 약 19GB 이상 | 24GB | Q4와 품질 차이는 작음 |
| `qwen2.5:14b-instruct-q5_K_M` | 11GB | 약 14GB | 16GB | 여유가 거의 없음 |
| **`qwen2.5:14b`** (Q4_K_M) | 9.0GB | **12.1GB (실측)** | 16GB | **현재 기본값, 평가 기준선** |
| `qwen2.5:14b-instruct-q3_K_M` | 7.3GB | 약 10.5GB | 12GB | 14b 유지하며 용량 절감. 품질 손실이 커지기 시작하는 구간 |
| `qwen2.5:7b` | 4.7GB | 약 6.5GB | 8GB | 한국어 품질·인용 형식 준수 저하 예상 |
| `qwen2.5:3b` | 1.9GB | 약 3.5GB | 4~6GB | 근거 선택(JSON 출력) 신뢰도가 낮을 가능성이 큼 |

### qwen3 (제외됨, 참고용)

| 태그 | 파일 크기 | 최대 컨텍스트 |
|---|---|---|
| `qwen3:32b` | 20GB | 40K |
| `qwen3:30b` (MoE) | 19GB | 256K |
| `qwen3:14b-q8_0` | 16GB | 40K |
| **`qwen3:14b`** (Q4_K_M) | 9.3GB | 40K |
| `qwen3:8b` | 5.2GB | 40K |
| `qwen3:4b` | 2.5GB | 256K |

### 모델을 줄일 때 주의할 점

1. **근거 선택(`EvidenceSelector`)이 조용히 무력화될 수 있다.** 작은 모델이 JSON 스키마를 못 지키면 fail-open으로 원래 hits가 통과한다. 에러는 나지 않지만 섹션 혼동 통과율(0.93)이 떨어진다.
2. **인용 `[n]` 표기와 `NOT_FOUND` 규칙 준수율**이 떨어지면 `sources` 필터링과 `found` 판정이 틀어진다.
3. 질의당 LLM 호출이 2번(선택 + 생성)이라, 느린 환경에서는 지연이 두 배로 늘어난다.
4. `bge-m3`(1.2GB)는 LLM을 바꿔도 그대로 필요하다. 검색 결과는 하드웨어와 무관하게 같다.

모델을 바꾸면 반드시 기준선과 비교한다.

```bash
python scripts/eval.py --generate --model <모델>
python scripts/eval_confusion.py --repeat 2 --model <모델>
```

모델 비교는 항상 근거 선택을 켠 기본 구성으로 한다(`--no-select` 쓰지 않음). 결과의 `select_stats`에서 근거 선택 실패(`parse_fail`) 횟수도 함께 본다.

평가 결과 수치는 `Context/MVP_performance.md`와 `README.md` 참고.

## 4. 기타

- `llama3.1:8b` (8.0B, Q4_K_M, 4.9GB)도 로컬에 설치돼 있지만 이 프로젝트에서는 쓰지 않는다.
- `Context/MVP_temp.md`의 "LLM: `qwen3:14b`" 표기는 초기 플랜 기준이다. 평가 후 기본값이 `qwen2.5:14b`로 바뀌었다.
- VLM 후보(`qwen2.5vl:7b`, `gemma3:12b`)는 3단계 계획으로만 있고 설치·측정하지 않았다.
