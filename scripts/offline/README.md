# 오프라인 설치 묶음 만들기 (우리 팀용)

인터넷 없는 내부망 PC에 코레일챗을 설치하려면, **인터넷 되는 Windows PC에서 설치 묶음을 먼저 만들어** USB로 옮깁니다. 이 문서는 묶음 만드는 쪽의 상세(옵션·문제 해결)입니다. 처음부터 끝까지 따라 하는 설치 문서는 두 가지입니다.

| 문서 | 언제 |
| --- | --- |
| [INSTALL.md](INSTALL.md) | **내부망 PC**(인터넷 없음)에 설치. 묶음 안에는 `설치방법.md`로 들어감 |
| [INSTALL_LOCAL.md](INSTALL_LOCAL.md) | 인터넷 되는 **이 PC**에 바로 설치 |

```
[인터넷 PC]  pack.ps1  →  ktx-offline-<커밋>\  ──USB──▶  [내부망 PC]  install.ps1
```

## 이 폴더에 있는 것

| 파일 | 하는 일 |
| --- | --- |
| `pack.ps1` | 설치 묶음을 만든다 (인터넷 PC에서 실행) |
| `env.server` | 내부망 서버에 깔릴 설정. 모델을 `qwen3.5:9b` 하나로 통일 |
| `install.ps1` | 내부망 PC에서 설치한다 (묶음 안의 것을 씀) |
| `INSTALL.md` | 내부망 PC 설치 설명서 (묶음 안에 `설치방법.md`로 들어감) |
| `INSTALL_LOCAL.md` | 이 PC에 바로 설치하는 설명서 |

KTX 프로젝트 전체 없이 **이 `offline` 폴더만 있어도** 묶음을 만들 수 있습니다. `pack.ps1`이 GitHub에서 저장소를 임시 폴더로 받아 묶고, 끝나면 지웁니다. 단, `env.server`는 꼭 `pack.ps1` 옆에 같이 두세요(없으면 `qwen2.5:14b` 기본 설정으로 묶임).

## 1. 준비 (인터넷 PC)

| 필요한 것 | 확인 | 없으면 |
| --- | --- | --- |
| Windows 10/11 64비트(x64) | | ARM PC는 안 됨 |
| git | `git --version` | `winget install --id Git.Git -e` 후 **PowerShell 새로 열기**. GitHub Desktop만으로는 안 됨 |
| Ollama | `ollama -v` | 없어도 됨. `pack.ps1`이 설치 파일을 받아 자동으로 깔고 진행 |
| 디스크 여유 | 약 20GB | 묶음 9~10GB + 작업용 임시 파일 |

`offline` 폴더만으로 묶으면 GitHub에서 코드를 받으므로, **고친 내용은 먼저 커밋·push**해야 묶음에 들어갑니다.

## 2. 묶음 만들기

**① `offline` 폴더 받기**

`offline` 폴더는 KTX 프로젝트 안의 `scripts\offline` 폴더입니다. 셋 중 편한 방법으로 받습니다.

- 팀에서 받은 `설치파일.zip`: 우클릭 → **압축 풀기** → 풀린 폴더 안의 `offline` 폴더를 씁니다(압축을 푼 위치에 따라 `설치파일\offline` 또는 `설치파일\설치파일\offline`).
- KTX 폴더가 있는 PC에서 복사: `KTX\scripts\offline` 폴더를 USB 등에 복사해 옵니다.
- GitHub에서 받기: KTX 저장소 페이지 → 초록색 **Code** 버튼 → **Download ZIP** → 압축 풀기 → 그 안의 `scripts\offline` 폴더를 씁니다.

**② `C:\ktx-pack` 폴더를 만들고, 그 안에 `offline` 폴더를 통째로 넣기**

탐색기에서 C: 드라이브에 `ktx-pack` 폴더를 새로 만들고 `offline` 폴더를 끌어다 놓으면 됩니다. 다 넣으면 이렇게 보여야 합니다.

```
C:\ktx-pack\
└─ offline\
   ├─ pack.ps1
   ├─ install.ps1
   ├─ env.server      ← 꼭 있어야 함 (빠지면 qwen2.5:14b로 묶임)
   └─ INSTALL.md 등
```

- 폴더 이름은 달라도 되지만, 경로에 한글·띄어쓰기는 넣지 마세요.
- 설치할 PC에 맞게 설정을 바꿀 거라면 지금 `C:\ktx-pack\offline\env.server`를 메모장으로 고칩니다(아래 '설치할 PC에 맞추기').

**③ PowerShell을 열고 실행**

시작 메뉴에서 **Windows PowerShell**을 열고 두 줄을 차례로 입력합니다.

```powershell
cd C:\ktx-pack\offline
powershell -ExecutionPolicy Bypass -File .\pack.ps1
```

> KTX 폴더가 이미 있는 PC(개발 PC)라면 ①·②를 건너뛰고 KTX 폴더에서 바로 실행해도 됩니다: `cd <KTX 폴더 경로>` → `powershell -ExecutionPolicy Bypass -File scripts\offline\pack.ps1`. 이때는 GitHub가 아니라 **그 PC의 커밋**을 묶고(커밋 안 한 수정은 빠짐), 묶음은 `KTX\dist\ktx-offline-xxxxxxx`에 생깁니다. 아래 경로들도 그 위치로 바꿔 읽으세요.

- 걸리는 시간: 인터넷 속도에 따라 15~40분 (대부분 모델 약 8GB 다운로드).
- Ollama를 처음 깔면 "Welcome to Ollama" 창이 잠깐 떴다가 닫힙니다. 신경 쓰지 않아도 됩니다.

진행 순서와 정상 출력:

```
저장소가 옆에 없어 받습니다: https://github.com/zzola1453/KTX.git
묶음: C:\ktx-pack\offline\ktx-offline-xxxxxxx (커밋 xxxxxxx)
모델: bge-m3, qwen3.5:9b
== 소스 / == 파이썬 3.12.10 · 패키지 wheel / == Qdrant / == Ollama
...
완료: C:\ktx-pack\offline\ktx-offline-xxxxxxx (9.x GB)        ← 초록색
```

### 자주 쓰는 옵션

| 옵션 | 뜻 |
| --- | --- |
| `-Out <폴더>` | 묶음을 만들 위치 |
| `-EnvFile <파일>` | `env.server` 대신 쓸 설정 파일 (모델 이름도 여기서 읽음) |
| `-Models a,b` | 담을 모델을 직접 지정 (예: `bge-m3,qwen2.5:7b`) |
| `-Ref <브랜치·커밋>` | GitHub의 다른 브랜치·커밋으로 묶기 |
| `-NoPull` | 모델을 새로 받지 않고 이 PC에 있는 것만 담기 |
| `-KorailData "<폴더>"` | 아침 안전교육용 코레일 자료를 함께 담기. 보통은 필요 없음: 설치 후 사업소가 안전교육 화면의 '위험성평가 자료'에서 직접 올림. 미리 넣어 보내야 할 때만 쓰고, **묶음을 외부로 보내지 말 것** |
| `-WithTts` | MeloTTS 음성 담기. 저장소 안의 `pack.ps1`로만 됨(`scripts\setup_tts.ps1`로 `.venv-tts`를 먼저 만듦) |

전체 옵션과 설치 내부 동작은 [docs/OFFLINE.md](../../docs/OFFLINE.md)를 보세요.

## 3. 옮기기

`ktx-offline-<커밋>` 폴더를 **통째로** USB에 복사합니다. 모델 파일 하나가 6GB를 넘으므로 USB는 **exFAT 또는 NTFS**여야 합니다(FAT32는 복사 실패). 그다음은 [INSTALL.md](INSTALL.md) 순서대로 설치합니다.

## 4. 이 PC에 바로 설치하기 (서버로 옮기지 않을 때)

USB 없이 묶음을 만든 PC에 그대로 설치하는 방법은 [INSTALL_LOCAL.md](INSTALL_LOCAL.md)에 따로 정리했습니다.

## 설치할 PC에 맞추기

내부망 PC에서는 모델을 받을 수 없으므로, **설치할 PC의 그래픽카드에 맞는 모델을 묶을 때 정해야 합니다.** [INSTALL.md 0번](INSTALL.md#0-설치할-pc-확인하기-묶음-만들기-전에)에 PC 확인 순서와 그래픽카드별 `env.server` 설정이 있습니다. 요약:

| 설치할 PC | `env.server` |
| --- | --- |
| NVIDIA 12GB 이상 | 그대로 |
| NVIDIA 8GB | `EMBED_ON_CPU=true` (채팅을 빠르게 하려면 `LLM_MODEL=qwen2.5:7b`도 — 모델이 하나 더 담김) |
| NVIDIA 6GB 이하·그래픽카드 없음 | `EMBED_ON_CPU=true`, `LLM_NUM_CTX=4096` (CPU로 돎, 시연용) |

- 설치할 PC에 Visual C++ 런타임이 없으면(새 Windows에 흔함) https://aka.ms/vs/17/release/vc_redist.x64.exe 를 묶음 폴더에 넣어 보내세요. `pack.ps1`은 이것을 담지 않습니다.
- 묶음을 만드는 PC와 설치할 PC는 둘 다 x64 Windows여야 합니다(ARM 불가).

## 문제 해결

| 증상 | 원인·해결 |
| --- | --- |
| `git이 필요합니다` | Git for Windows 설치 후 PowerShell 새로 열기 |
| `git clone 실패` | 인터넷 연결, 저장소 주소(`-Repo`) 확인 |
| `ollama pull 실패` | Ollama 서버가 꺼져 있음 → 시작 메뉴에서 Ollama 실행 후 다시 |
| `모델 파일이 없습니다: C:\Users\...\.ollama\models\manifests\...` | 그 PC의 Ollama가 Windows가 아니라 **WSL(Ubuntu) 안에서** 돌아 모델이 WSL 쪽에 저장됨(개발 PC에 흔함). 확인: `Get-NetTCPConnection -LocalPort 11434 -State Listen \| % { (Get-Process -Id $_.OwningProcess).Name }`가 `wslrelay`면 WSL. 해결: 모델 폴더를 지정해 다시 실행 → `powershell -ExecutionPolicy Bypass -File .\pack.ps1 -OllamaModels "\\wsl.localhost\Ubuntu\usr\share\ollama\.ollama\models" -NoPull` (이미 받은 파일은 건너뜀. 배포판 이름이 Ubuntu가 아니면 `wsl -l -v`로 확인해 바꿈) |
| 중간에 멈춤 | 다시 실행하면 이미 받은 파일은 `이미 있음`으로 건너뜀. 처음부터 하려면 묶음 폴더를 지우고 실행 |
| 묶음에 옛 코드가 들어감 | 커밋·push 안 함. push 후 다시 묶기 |
