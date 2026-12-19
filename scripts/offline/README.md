# 오프라인 설치 묶음 만들기 (우리 팀용)

인터넷 없는 내부망 PC에 코레일챗을 설치하려면, **인터넷 되는 Windows PC에서 설치 묶음을 먼저 만들어** USB로 옮깁니다. 묶음을 만든 PC에 그대로 설치해 쓸 수도 있습니다([4번](#4-이-pc에-바로-설치하기-서버로-옮기지-않을-때)). 이 문서는 묶음을 만드는 방법이고, 내부망 PC에서 설치하는 방법은 [INSTALL.md](INSTALL.md)에 있습니다(묶음 안에는 `설치방법.md`로 들어감).

```
[인터넷 PC]  pack.ps1  →  ktx-offline-<커밋>\  ──USB──▶  [내부망 PC]  install.ps1
```

## 이 폴더에 있는 것

| 파일 | 하는 일 |
| --- | --- |
| `pack.ps1` | 설치 묶음을 만든다 (인터넷 PC에서 실행) |
| `env.server` | 내부망 서버에 깔릴 설정. 모델을 `qwen3.5:9b` 하나로 통일 |
| `install.ps1` | 내부망 PC에서 설치한다 (묶음 안의 것을 씀) |
| `INSTALL.md` | 설치하는 사람용 설명서 |

KTX 저장소 없이 **이 폴더만 복사해 와도** 묶음을 만들 수 있습니다. `pack.ps1`이 GitHub에서 저장소를 임시 폴더로 받아 묶고, 끝나면 지웁니다. 단, `env.server`는 꼭 `pack.ps1` 옆에 같이 두세요(없으면 `qwen2.5:14b` 기본 설정으로 묶임).

## 1. 준비 (인터넷 PC)

| 필요한 것 | 확인 | 없으면 |
| --- | --- | --- |
| Windows 10/11 64비트 | | |
| git | `git --version` | `winget install --id Git.Git -e` 후 **PowerShell 새로 열기**. GitHub Desktop만으로는 안 됨 |
| Ollama | `ollama -v` | 없어도 됨. `pack.ps1`이 설치 파일을 받아 자동으로 깔고 진행 |
| 디스크 여유 | 약 20GB | 묶음 9~10GB + 작업용 임시 파일 |

GitHub에서 받아 쓰므로, **고친 내용은 먼저 커밋·push**해야 묶음에 들어갑니다(커밋 안 한 수정은 빠짐).

## 2. 묶음 만들기

```powershell
mkdir C:\ktx-pack
Copy-Item -Recurse "<KTX 저장소>\scripts\offline" C:\ktx-pack\
cd C:\ktx-pack\offline
powershell -ExecutionPolicy Bypass -File .\pack.ps1
```

- 저장소 안의 `scripts\offline\pack.ps1`을 바로 실행해도 됩니다. 그때는 묶음이 `<저장소>\dist\ktx-offline-<커밋>`에 생깁니다. 저장소가 OneDrive 안에 있으면 9GB가 동기화되므로 `-Out C:\ktx-pack\out`처럼 밖으로 빼세요.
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
| `-KorailData "<폴더>"` | 아침 안전교육용 코레일 자료를 함께 담기. **개인 연락처가 있으니 묶음을 외부로 보내지 말 것** |
| `-WithTts` | MeloTTS 음성 담기. 저장소 안의 `pack.ps1`로만 됨(`scripts\setup_tts.ps1`로 `.venv-tts`를 먼저 만듦) |

전체 옵션과 설치 내부 동작은 [docs/OFFLINE.md](../../docs/OFFLINE.md)를 보세요.

## 3. 옮기기

`ktx-offline-<커밋>` 폴더를 **통째로** USB에 복사합니다. 모델 파일 하나가 6GB를 넘으므로 USB는 **exFAT 또는 NTFS**여야 합니다(FAT32는 복사 실패). 그다음은 [INSTALL.md](INSTALL.md) 순서대로 설치합니다.

## 4. 이 PC에 바로 설치하기 (서버로 옮기지 않을 때)

묶음을 만든 PC를 그대로 서버로 쓸 때는 USB로 옮길 필요 없이, 만든 묶음 안의 `install.ps1`을 바로 실행합니다.

```powershell
cd C:\ktx-pack\offline
dir                                        # ktx-offline-xxxxxxx 폴더 이름 확인
powershell -ExecutionPolicy Bypass -File .\ktx-offline-xxxxxxx\install.ps1
```

- **빨리 끝납니다**: Ollama와 모델이 이미 이 PC에 있어서 Ollama 설치·모델 복사를 건너뜁니다.
- **개발용 저장소와 따로 설치됩니다**: 프로그램은 `C:\ktx`에 깔리고, git으로 받은 KTX 폴더(OneDrive 등)는 건드리지 않습니다.
- **먼저 개발용 서버를 끄세요**: 개발할 때 띄운 `uvicorn`(8000번)이나 Docker Qdrant(6333번)가 떠 있으면 포트가 겹칩니다. Docker Qdrant는 저장소에서 `docker compose down`.
- **방화벽은 필요 없습니다**: 이 PC에서만 쓰면 `-OpenFirewall` 없이 `http://127.0.0.1:8000/`으로 접속합니다. 같은 사내망의 다른 PC에서도 쓰려면 관리자 PowerShell에서 `-OpenFirewall`을 붙여 한 번 더 실행합니다.
- **로그온하면 자동으로 켜집니다**: 작업 스케줄러 `KTX-Server`가 창 없이 서버를 띄웁니다. PC를 끄거나 로그아웃하면 서버도 멈추니, 계속 쓸 PC면 절전 모드를 끄세요.
- **설치 후 묶음 폴더**: 내용이 `C:\ktx`와 Ollama 모델 폴더로 복사되므로 지워도 됩니다. 다시 설치하거나 다른 PC에도 깔 때를 위해 보관해 두는 것이 편합니다.
- **갱신**: 코드를 고쳐 push한 뒤 `pack.ps1`로 묶음을 다시 만들고, 새 묶음의 `install.ps1`을 실행합니다. 설정(`C:\ktx\.env`)·올린 자료·기록은 그대로 남습니다.

설치 확인과 평소 운영(재시작, 설정, 로그)은 [INSTALL.md](INSTALL.md)의 3~4번과 같습니다.

## 서버 GPU가 8GB 이하라면

`qwen3.5:9b`와 검색 모델이 GPU에 다 안 들어가 일부가 CPU로 돌고 답이 몇 배 느려집니다. 묶기 전에 `env.server`에서 다음을 바꾸세요(설치 후 `C:\ktx\.env`에서 바꿔도 됨).

```
EMBED_ON_CPU=true
```

그래도 느리면 `LLM_NUM_CTX=4096`으로 줄입니다. 설치 후 `ollama ps`의 PROCESSOR 칸이 `100% GPU`면 정상입니다.

## 문제 해결

| 증상 | 원인·해결 |
| --- | --- |
| `git이 필요합니다` | Git for Windows 설치 후 PowerShell 새로 열기 |
| `git clone 실패` | 인터넷 연결, 저장소 주소(`-Repo`) 확인 |
| `ollama pull 실패` | Ollama 서버가 꺼져 있음 → 시작 메뉴에서 Ollama 실행 후 다시 |
| 중간에 멈춤 | 다시 실행하면 이미 받은 파일은 `이미 있음`으로 건너뜀. 처음부터 하려면 묶음 폴더를 지우고 실행 |
| 묶음에 옛 코드가 들어감 | 커밋·push 안 함. push 후 다시 묶기 |
