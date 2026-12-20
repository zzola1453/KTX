# 코레일챗 설치 — 이 PC에 바로 설치 (인터넷 되는 PC)

인터넷이 되는 PC 한 대에 코레일챗을 설치해 쓰는 방법입니다. 설치 묶음을 만든 뒤 **USB로 옮기지 않고 같은 PC에 바로 설치**합니다. 개발용 KTX 폴더와 별개로 `C:\ktx`에 깔리고, 로그온하면 자동으로 켜집니다. 질문과 자료는 이 PC 밖으로 나가지 않습니다(모델은 로컬에서 돎).

```
[이 PC] pack.ps1 → ktx-offline-xxxxxxx 폴더 → install.ps1 → C:\ktx
```

> 인터넷 없는 내부망 서버에 설치할 거라면 [INSTALL.md](INSTALL.md)를 보세요.

## 1. 준비

| 필요한 것 | 확인 | 없으면 |
| --- | --- | --- |
| Windows 10/11 64비트(x64), 인터넷 | 설정 → 시스템 → 정보 → "시스템 종류" | ARM(Snapdragon 등) PC는 안 됨 |
| 메모리(RAM) | 작업 관리자 → 성능 → 메모리 | 16GB 이상 (그래픽카드가 없으면 32GB 권장) |
| Visual C++ 런타임 | `Test-Path C:\Windows\System32\vcruntime140.dll` → `True` | https://aka.ms/vs/17/release/vc_redist.x64.exe 받아 설치(관리자). 없으면 설치 중 Qdrant가 안 뜸 |
| git | `git --version` | `winget install --id Git.Git -e` 후 **PowerShell 새로 열기**. GitHub Desktop만으로는 안 됨 |
| Ollama | `ollama -v` | 없어도 됨. `pack.ps1`이 자동으로 깔고 진행 |
| 디스크 여유 | 약 20GB | 묶음 9~10GB + 작업용 임시 파일 |
| `offline` 폴더 | `pack.ps1`, `install.ps1`, `env.server`가 같이 있는지 | 아래 ①에서 받음. **`env.server`가 빠지면 `qwen2.5:14b`로 묶임** |

KTX 프로젝트 전체는 없어도 됩니다. `offline` 폴더만 있으면 `pack.ps1`이 GitHub에서 최신 코드를 받아 묶습니다(코드를 고쳤다면 먼저 GitHub에 push).

**그래픽카드에 맞게 설정하세요.** 작업 관리자 → 성능 → GPU에서 그래픽카드와 "전용 GPU 메모리"를 보고, [INSTALL.md 0번 ②](INSTALL.md#0-설치할-pc-확인하기-묶음-만들기-전에)의 표대로 `offline\env.server`를 **묶기 전에** 고칩니다(NVIDIA 12GB 이상이면 그대로). 경로에 한글·띄어쓰기가 없는 폴더(`C:\ktx-pack` 등)를 쓰세요. 이미 Ollama가 깔려 있으면 최신 버전으로 업데이트해 두세요(오래된 버전은 모델을 못 읽음).

**개발용 서버가 떠 있다면 먼저 끄세요.** 개발할 때 띄운 `uvicorn`(8000번)이나 Docker Qdrant(6333번)가 있으면 포트가 겹칩니다. Docker Qdrant는 KTX 저장소에서 `docker compose down`.

## 2. 설치 묶음 만들기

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
- 설치할 PC에 맞게 설정을 바꿀 거라면 지금 `C:\ktx-pack\offline\env.server`를 메모장으로 고칩니다(1번의 그래픽카드 설정).

**③ PowerShell을 열고 실행**

시작 메뉴에서 **Windows PowerShell**을 열고 두 줄을 차례로 입력합니다.

```powershell
cd C:\ktx-pack\offline
powershell -ExecutionPolicy Bypass -File .\pack.ps1
```

> KTX 폴더가 이미 있는 PC(개발 PC)라면 ①·②를 건너뛰고 KTX 폴더에서 바로 실행해도 됩니다: `cd <KTX 폴더 경로>` → `powershell -ExecutionPolicy Bypass -File scripts\offline\pack.ps1`. 이때는 GitHub가 아니라 **그 PC의 커밋**을 묶고(커밋 안 한 수정은 빠짐), 묶음은 `KTX\dist\ktx-offline-xxxxxxx`에 생깁니다. 아래 경로들도 그 위치로 바꿔 읽으세요.

인터넷 속도에 따라 15~40분 걸립니다(대부분 모델 약 8GB 다운로드). 마지막에 초록색으로 다음이 나오면 끝입니다.

```
완료: C:\ktx-pack\offline\ktx-offline-xxxxxxx (9.x GB)
```

- 받은 모델 등이 `C:\ktx-pack\offline\ktx-offline-xxxxxxx` 폴더 하나에 모입니다(이 폴더가 "설치 묶음").
- 중간에 멈췄다면 같은 명령을 다시 실행하세요. 이미 받은 파일은 건너뜁니다.
- 1번에서 정한 대로 `env.server`를 묶기 전에 고쳤는지 확인하세요. 시작할 때 나오는 `모델:` 줄에 바꾼 모델이 있어야 합니다.

## 3. 이 PC에 설치

묶음을 만든 PowerShell 창에서 이어서 실행합니다. 방금 만든 묶음을 자동으로 찾아 설치합니다.

```powershell
$bundle = Get-ChildItem C:\ktx-pack\offline -Directory -Filter "ktx-offline-*" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
powershell -ExecutionPolicy Bypass -File "$($bundle.FullName)\install.ps1"
```

마지막에 초록색으로 다음이 나오면 끝입니다.

```
설치 완료: xxxxxxx
  이 PC: http://127.0.0.1:8000/
```

- Ollama와 모델이 이미 이 PC에 있어서 Ollama 설치·모델 복사를 건너뛰어 빨리 끝납니다.
- 프로그램은 `C:\ktx`에 설치됩니다. 개발용 KTX 폴더(OneDrive 등)는 건드리지 않습니다.
- 이 PC에서만 쓰면 방화벽 설정(`-OpenFirewall`)은 필요 없습니다. 같은 네트워크의 다른 PC에서도 쓰려면 관리자 PowerShell에서 같은 명령 끝에 `-OpenFirewall`을 붙여 한 번 더 실행합니다.
- 설치가 끝나면 묶음 폴더(`C:\ktx-pack`)는 지워도 됩니다. 다른 PC에도 깔 생각이면 보관해 두세요.

## 4. 잘 됐는지 확인

1. 브라우저에서 `http://127.0.0.1:8000/`을 엽니다. 코레일챗 채팅 화면이 나와야 합니다.
2. 질문을 하나 합니다. 예: `열차 화재 시 차장 조치는?` → 답에 `[1]` 같은 근거 번호와 출처 카드가 붙으면 정상입니다.
3. 검은 창이 떠 있지 않아야 합니다(서버는 창 없이 돎).
4. PowerShell에서 `ollama ps` → PROCESSOR 칸이 `100% GPU`면 좋고, `CPU`가 섞여 있으면 6번의 '답이 느리다면'을 보세요(그래픽카드가 없는 PC는 `100% CPU`가 정상).

## 5. 아침 안전교육 브리핑 자료 올리기

브리핑은 사업소의 **위험성평가표(.hwpx)**와 **안전보건상 위험정보(.hwp)**를 근거로 만듭니다. 이 두 파일은 코레일 자료라 설치 묶음에 들어 있지 않으니, 처음 한 번 직접 올립니다.

1. 브라우저에서 `http://127.0.0.1:8000/briefing` (화면 위 **안전교육** 메뉴)을 엽니다.
2. 맨 위 **위험성평가 자료** → **자료 올리기**에서 두 파일을 한 번에 고르고 **올리기**를 누릅니다.
3. 두 줄 모두 ✓가 되고 "코드 56개를 읽었습니다"처럼 나오면 끝입니다.

- 파일 이름은 달라도 됩니다(`5._안전보건상_위험정보.hwp`처럼 바뀌어 있어도 됨). 양식을 확인한 뒤 저장하고, 다른 파일(예: 위험성평가 대상 리스트)은 거절합니다.
- 자료는 이 PC(`C:\ktx\Data\코레일 자료\`)에만 저장되고 밖으로 나가지 않습니다. 재설치·갱신해도 지워지지 않습니다.
- 위험성평가표가 개정되면 같은 곳(**자료 바꾸기**)에서 새 파일을 올리면 바로 반영됩니다. 이전 파일은 하나 보관됩니다.

## 6. 평소 운영

| 하고 싶은 것 | 방법 |
| --- | --- |
| 서버 켜기 | 로그온하면 자동으로 켜집니다 (작업 스케줄러 `KTX-Server`, 창 없음) |
| 서버 다시 시작 | `powershell -ExecutionPolicy Bypass -File C:\ktx\scripts\restart.ps1` → `다시 시작 완료` |
| 매뉴얼 등 자료 올리기 | 채팅 화면의 **자료실**에서 PDF·Word·엑셀·텍스트 올리기 (몇 초 안에 반영) |
| 설정 바꾸기 | `C:\ktx\.env`를 메모장으로 고친 뒤 서버 다시 시작 |
| 기록 보기 | `C:\ktx\Data\using\server.log` |
| 전체 다시 색인 | 설치 명령 끝에 `-Reindex`를 붙여 다시 실행 |

- 작업 스케줄러만 껐다 켜면(`Stop-ScheduledTask`) 안에서 돌던 옛 서버가 남아 바뀐 내용이 반영되지 않습니다. 꼭 `restart.ps1`을 쓰세요.
- 서버는 로그온한 동안에만 돕니다. 계속 쓸 PC면 자동 로그온을 켜거나 로그온 상태를 유지하고, 전원 옵션에서 **절전 모드를 끄세요**.

### 답이 느리다면

[INSTALL.md 0번 ②](INSTALL.md#0-설치할-pc-확인하기-묶음-만들기-전에)의 표대로 설정됐는지 `C:\ktx\.env`를 확인합니다. `EMBED_ON_CPU=true`, `LLM_NUM_CTX=4096`은 여기서 바꾸고 서버를 다시 시작하면 됩니다. 모델(`LLM_MODEL`)을 바꾸려면 이 PC는 인터넷이 되므로 `ollama pull <모델>` 후 `.env`를 고치고 서버를 다시 시작해도 됩니다.

질문을 하나 한 뒤 `ollama ps`의 PROCESSOR 칸이 `100% GPU`면 그래픽카드로 도는 것입니다. `CPU`가 섞여 있으면 그래픽카드 메모리가 부족한 것이고, 그래픽카드가 없는 PC는 `100% CPU`가 정상입니다.

## 7. 새 버전으로 갱신

코드를 고쳤다면 GitHub에 push한 뒤 **2·3번을 다시** 합니다. `C:\ktx`는 지우지 않아도 되며, 프로그램만 새 버전으로 바뀝니다.

1. 옛 `C:\ktx-pack` 폴더를 지웁니다(탐색기에서 삭제).
2. 2번 ①·②대로 **최신** `offline` 폴더를 받아 새 `C:\ktx-pack` 안에 넣습니다.
3. PowerShell에서 실행합니다.

```powershell
cd C:\ktx-pack\offline
powershell -ExecutionPolicy Bypass -File .\pack.ps1
$bundle = Get-ChildItem C:\ktx-pack\offline -Directory -Filter "ktx-offline-*" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
powershell -ExecutionPolicy Bypass -File "$($bundle.FullName)\install.ps1"
```

갱신해도 다음은 그대로 남습니다: 설정(`C:\ktx\.env`), 자료실에 올린 문서, 위험성평가 자료, 색인, 대화 기록, 만든 보고서·견적·브리핑 기록, 검수 결과.

## 8. 문제 해결

| 증상 | 확인할 것 |
| --- | --- |
| 포트가 이미 쓰이고 있다는 오류 | 개발용 `uvicorn`·Docker Qdrant를 끄고 다시 설치 |
| `git이 필요합니다` | Git for Windows 설치 후 PowerShell 새로 열기 |
| `모델 파일이 없습니다: C:\Users\...\.ollama\models\manifests\...` | 그 PC의 Ollama가 Windows가 아니라 **WSL(Ubuntu) 안에서** 돌아 모델이 WSL 쪽에 저장됨(개발 PC에 흔함). 확인: `Get-NetTCPConnection -LocalPort 11434 -State Listen \| % { (Get-Process -Id $_.OwningProcess).Name }`가 `wslrelay`면 WSL. 해결: 모델 폴더를 지정해 다시 실행 → `powershell -ExecutionPolicy Bypass -File .\pack.ps1 -OllamaModels "\\wsl.localhost\Ubuntu\usr\share\ollama\.ollama\models" -NoPull` (이미 받은 파일은 건너뜀. 배포판 이름이 Ubuntu가 아니면 `wsl -l -v`로 확인해 바꿈) |
| 묶음에 옛 코드가 들어감 | 고친 코드를 push하지 않음 → push 후 2·3번 다시 |
| `서버가 300초 안에 정상 상태가 되지 않았습니다` | 처음엔 모델을 올리느라 느릴 수 있음. 1~2분 뒤 브라우저로 다시 접속. 계속 안 되면 `server.log` 끝부분 확인 |
| `Ollama에 모델이 안 보입니다` | 다른 Windows 계정으로 Ollama가 돌고 있지 않은지 확인. 환경변수 `OLLAMA_MODELS`가 있으면 그 폴더를 씀 |
| 화면이 안 열림 | `powershell -ExecutionPolicy Bypass -File C:\ktx\scripts\restart.ps1` |
| 설정·파일을 바꿨는데 그대로임 | 옛 서버가 남아 있음 → `restart.ps1` |
| 안전교육에서 "위험성평가표가 없습니다" | 5번대로 두 파일 올리기 |
| 답이 매우 느림 | 6번의 '답이 느리다면' |
| `Qdrant 이(가) 60초 안에 뜨지 않았습니다` | Visual C++ 런타임 없음 → 1번 표의 vc_redist 설치. 그래도 안 되면 `C:\ktx\tools\qdrant\qdrant.log`, 백신 차단 확인 |
| 서버는 떴는데 답을 못 함 | Ollama가 오래된 버전 → Ollama 업데이트 후 `restart.ps1` |
| "스크립트를 실행할 수 없습니다" | 회사 그룹 정책이 막음 → 전산 담당자에게 PowerShell 스크립트 실행 허용 요청 |
| 브리핑 음성이 기계음 | 고음질 음성(MeloTTS)을 묶지 않아 Windows 음성으로 대신한 것. 정상 동작 |
| "Welcome to Ollama" 창이 뜸 | Ollama를 처음 깔면 뜨는 안내 창. 닫아도 됨 |

문의할 때는 빨간 오류 메시지와 `server.log` 끝 20줄을 함께 보내 주세요.

```powershell
Get-Content C:\ktx\Data\using\server.log -Tail 20
```

## 주의

- 로그인 기능이 없습니다. **인터넷에 공개하지 말고 사내망(또는 이 PC)에서만** 쓰세요.
- `C:\ktx\Data` 폴더와 코레일 자료를 넣은 묶음에는 내부 자료가 있습니다. 외부 메일·클라우드로 보내지 마세요.
