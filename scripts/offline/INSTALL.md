# 코레일챗 설치 — 내부망 PC (인터넷 없는 서버)

인터넷이 안 되는 내부망 PC에 설치하는 방법입니다. **인터넷 되는 PC에서 설치 묶음을 만들어** USB로 옮긴 뒤, 내부망 PC에서 스크립트 하나로 설치합니다. 설치 중에는 인터넷을 쓰지 않고, 질문과 자료는 서버 밖으로 나가지 않습니다.

```
[인터넷 PC] pack.ps1 → ktx-offline-xxxxxxx 폴더 ──USB──▶ [내부망 PC] install.ps1 → C:\ktx
```

> 인터넷 되는 PC 한 대에 그대로 설치해 쓸 거라면 [INSTALL_LOCAL.md](INSTALL_LOCAL.md)를 보세요.
>
> 설치 묶음을 이미 받았다면 0번으로 PC를 확인한 뒤 3번부터 하면 됩니다(묶음 안의 이 문서는 `설치방법.md`).

## 0. 설치할 PC 확인하기 (묶음 만들기 전에)

내부망 PC에서는 모델을 새로 받을 수 없으므로, **그 PC에 맞는 모델을 묶음에 미리 담아야 합니다.** 묶기 전에 설치할 PC를 먼저 확인하세요.

**① 기본 조건** (하나라도 아니면 설치되지 않음)

| 항목 | 확인 방법 | 조건 |
| --- | --- | --- |
| Windows 종류 | 설정 → 시스템 → 정보 → "시스템 종류" | **64비트, x64 기반 프로세서**. ARM(Snapdragon 등) PC는 안 됨. Windows 10·11, Windows Server 2016 이상 |
| 메모리(RAM) | 작업 관리자 → 성능 → 메모리 | 16GB 이상 (그래픽카드가 없으면 32GB 권장) |
| 디스크 | 파일 탐색기 → 내 PC | 설치할 드라이브에 여유 20GB 이상 + 모델이 들어갈 사용자 폴더 드라이브(보통 C:)에 10GB |
| Visual C++ 런타임 | PowerShell: `Test-Path C:\Windows\System32\vcruntime140.dll` | `True`여야 함. `False`면 아래 ③ |

**② 그래픽카드에 맞는 설정** — 작업 관리자 → 성능 → GPU에서 이름과 "전용 GPU 메모리"를 봅니다. 그래픽카드가 여러 개면 NVIDIA 쪽을 봅니다.

| 이 PC의 그래픽카드 | 묶기 전에 `env.server`에서 바꿀 것 | 예상 속도 |
| --- | --- | --- |
| NVIDIA, 메모리 12GB 이상 | 바꿀 것 없음 (기본값) | 빠름 |
| NVIDIA, 메모리 8GB | `EMBED_ON_CPU=true` | 채팅 답 20~30초(모델 일부가 CPU로 돎) |
| NVIDIA, 메모리 8GB인데 채팅을 빠르게 | `EMBED_ON_CPU=true`, `LLM_MODEL=qwen2.5:7b` (안전교육은 그대로 `qwen3.5:9b`) | 채팅 답 4초 안팎. 채팅과 안전교육을 번갈아 쓰면 모델을 바꿔 올리느라 첫 답이 늦음 |
| NVIDIA 6GB 이하, 또는 NVIDIA 없음 (Intel·AMD 내장 그래픽) | `EMBED_ON_CPU=true`, `LLM_NUM_CTX=4096` | CPU로 돎. 답 하나에 수십 초~수 분, 안전교육 계획서 읽기는 더 오래 걸림. 시연·시험용으로만 |

- `env.server`는 `offline` 폴더 안에 있습니다. 메모장으로 열어 해당 줄을 고치고 저장합니다.
- 모델 이름(`LLM_MODEL` 등)을 바꾸면 `pack.ps1`이 그 모델을 담습니다. 설치 후 `C:\ktx\.env`에서 **묶음에 없는 모델로 바꾸면 동작하지 않습니다**(내부망이라 받을 수 없음).
- `EMBED_ON_CPU`·`LLM_NUM_CTX`는 설치 후 `C:\ktx\.env`에서 바꿔도 됩니다.
- AMD 그래픽카드 일부는 Ollama가 GPU로 쓰기도 하지만 이 프로그램에서 확인하지 않았습니다. 설치 후 `ollama ps`로 확인하세요(4번).

**③ Visual C++ 런타임이 없는 PC** (새로 설치한 Windows에 흔함)

없으면 설치 중 `Qdrant 이(가) 60초 안에 뜨지 않았습니다`로 멈춥니다. 묶음 만들 때 같이 받아 갑니다.

1. 인터넷 PC에서 https://aka.ms/vs/17/release/vc_redist.x64.exe 를 받아 묶음 폴더(`ktx-offline-xxxxxxx`) 안에 넣습니다.
2. 내부망 PC에서 그 파일을 더블클릭해 설치합니다(관리자 권한 필요, 재부팅하라고 하면 재부팅).
3. 그다음 3번 설치를 진행합니다.

**④ 이미 Ollama가 깔린 PC**

설치 스크립트는 Ollama가 이미 있으면 새로 깔지 않습니다. 그 Ollama가 오래된 버전이면 모델을 못 읽어 서버가 뜨지 않습니다.

- 내부망 PC에서 `ollama -v`로 버전을 보고, 묶음 폴더의 `bundle.json`에 적힌 `"ollama"` 버전보다 낮으면 묶음의 `installers\OllamaSetup.exe`를 먼저 실행해 업데이트합니다.
- 다른 Windows 계정으로 Ollama가 돌고 있으면 그 계정에서 끄고 설치합니다(모델 폴더가 계정마다 다름).

**⑤ 그 밖에**

- 설치 폴더·묶음 폴더 경로에는 **한글·띄어쓰기를 넣지 마세요**(예: `D:\ktx-offline-xxxxxxx`, `C:\ktx`처럼).
- C: 드라이브가 부족하면 설치할 때 `-InstallDir D:\ktx`를 붙입니다. 모델(약 8GB)은 사용자 폴더(`C:\Users\<이름>\.ollama`)에 들어가므로, 거기도 부족하면 설치 전에 환경변수 `OLLAMA_MODELS`를 `D:\ollama-models`처럼 정해 둡니다(시스템 → 고급 시스템 설정 → 환경 변수 → 사용자 변수 → 새로 만들기, PowerShell을 새로 열기).
- 8000·6333·11434번 포트를 쓰는 다른 프로그램이 있으면 끄고 설치합니다. 확인: `Get-NetTCPConnection -LocalPort 8000,6333,11434 -State Listen -ErrorAction SilentlyContinue`(아무것도 안 나오면 정상, Ollama가 이미 떠 있으면 11434는 나와도 됨).
- 백신·보안 프로그램이 `qdrant.exe`나 `ollama.exe`를 막으면 보안 담당자에게 `C:\ktx` 폴더 예외를 요청합니다.
- `-ExecutionPolicy Bypass`를 붙였는데도 "스크립트를 실행할 수 없습니다"가 나오면 회사 그룹 정책이 막은 것입니다. 전산 담당자에게 PowerShell 스크립트 실행 허용을 요청하세요.

## 1. 설치 묶음 만들기 (인터넷 되는 PC)

| 필요한 것 | 확인 | 없으면 |
| --- | --- | --- |
| Windows 10/11 64비트(x64), 인터넷 | | ARM PC는 안 됨. 설치할 PC와 같은 x64용 파일이 묶임 |
| git | `git --version` | `winget install --id Git.Git -e` 후 **PowerShell 새로 열기**. GitHub Desktop만으로는 안 됨 |
| Ollama | `ollama -v` | 없어도 됨. `pack.ps1`이 자동으로 깔고 진행 |
| 디스크 여유 | 약 20GB | 묶음 9~10GB + 작업용 임시 파일 |
| `offline` 폴더 | `pack.ps1`, `install.ps1`, `env.server`가 같이 있는지 | 아래 ①에서 받음. **`env.server`가 빠지면 `qwen2.5:14b`로 묶임** |

KTX 프로젝트 전체는 없어도 됩니다. `offline` 폴더만 있으면 `pack.ps1`이 GitHub에서 최신 코드를 받아 묶습니다(코드를 고쳤다면 먼저 GitHub에 push).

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
- 설치할 PC에 맞게 설정을 바꿀 거라면 지금 `C:\ktx-pack\offline\env.server`를 메모장으로 고칩니다(0번 ②).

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
- 0번 ②에서 정한 대로 `env.server`를 **묶기 전에** 고쳐 두세요. 모델을 바꿨다면 시작할 때 나오는 `모델:` 줄에 그 모델이 있는지 확인합니다.
- Visual C++ 런타임이 없는 PC라면 0번 ③의 `vc_redist.x64.exe`를 묶음 폴더에 넣습니다.

## 2. USB로 옮기기

`ktx-offline-xxxxxxx` 폴더를 **통째로** USB에 복사합니다.

- 모델 파일 하나가 6GB를 넘어서 USB는 **exFAT 또는 NTFS**여야 합니다. FAT32면 복사 중 실패합니다(USB 우클릭 → 속성에서 확인).
- 코레일 내부 보안 규정상 USB 반입 절차가 있으면 그에 따르세요.

## 3. 내부망 PC에 설치

**준비**

- [ ] 0번 확인을 마쳤고, 그 PC에 맞게 묶은 묶음이다
- [ ] (NVIDIA 그래픽카드라면) 드라이버가 깔려 있다: PowerShell에서 `nvidia-smi`가 표를 출력
- [ ] Visual C++ 런타임: `Test-Path C:\Windows\System32\vcruntime140.dll`이 `True` (아니면 0번 ③)
- [ ] 이 PC를 계속 쓸 Windows 계정으로 로그온했다 (서버는 설치한 계정이 로그온할 때 켜짐)
- [ ] 관리자 권한은 없어도 됩니다 (다른 PC에서 접속하게 할 때, VC++ 런타임을 깔 때만 필요)

**설치**

1. USB의 `ktx-offline-xxxxxxx` 폴더를 PC에 복사합니다. 예: `D:\ktx-offline-xxxxxxx`
2. 시작 메뉴에서 **Windows PowerShell**을 열고 실행합니다. 경로는 1에서 복사한 위치로 바꿉니다.
   ```powershell
   powershell -ExecutionPolicy Bypass -File D:\ktx-offline-xxxxxxx\install.ps1
   ```
3. 마지막에 초록색으로 다음이 나오면 끝입니다.
   ```
   설치 완료: xxxxxxx
     이 PC: http://127.0.0.1:8000/
     사내망: http://192.168.x.x:8000/
   ```

- 프로그램은 `C:\ktx`에 설치됩니다. 다른 곳에 두려면 끝에 `-InstallDir D:\ktx`를 붙입니다.
- Ollama를 처음 깔 때 "Welcome to Ollama" 창이 잠깐 뜰 수 있습니다. 자동으로 닫히며, 남아 있으면 닫아도 됩니다.
- 노란색 `경고:`는 대부분 진행에 문제없습니다. `NVIDIA 드라이버(nvidia-smi)가 보이지 않습니다`는 그래픽카드가 없는 PC면 그대로 진행해도 됩니다(CPU로 돎). 빨간 글씨로 멈추면 8번을 보세요.

**다른 PC에서도 접속하게 하기** (보통 서버라면 필요)

시작 메뉴에서 PowerShell을 **우클릭 → 관리자 권한으로 실행**한 뒤, 같은 명령 끝에 `-OpenFirewall`을 붙여 한 번 더 실행합니다.

```powershell
powershell -ExecutionPolicy Bypass -File D:\ktx-offline-xxxxxxx\install.ps1 -OpenFirewall
```

그다음 다른 PC 브라우저에서 설치 완료 화면의 `사내망: http://192.168.x.x:8000/` 주소로 접속합니다. 안 열리면 Windows 설정 → 네트워크에서 현재 네트워크 프로필이 **공용**인지 확인하고 **개인**(또는 도메인)으로 바꿉니다.

## 4. 잘 됐는지 확인

1. 브라우저에서 `http://127.0.0.1:8000/`을 엽니다. 코레일챗 채팅 화면이 나와야 합니다.
2. 질문을 하나 합니다. 예: `열차 화재 시 차장 조치는?` → 답에 `[1]` 같은 근거 번호와 출처 카드가 붙으면 정상입니다.
3. 검은 창이 떠 있지 않아야 합니다(서버는 창 없이 돎).
4. PowerShell에서 `ollama ps` → PROCESSOR 칸이 `100% GPU`면 좋고, `CPU`가 섞여 있으면 6번의 '답이 느리다면'을 보세요(그래픽카드가 없는 PC는 `100% CPU`가 정상).
5. 다른 PC에서 쓸 거라면, 그 PC 브라우저로 `http://<서버 IP>:8000/`이 열리는지 확인합니다.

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

0번 ②의 표대로 설정됐는지 `C:\ktx\.env`를 확인합니다. `EMBED_ON_CPU=true`, `LLM_NUM_CTX=4096`은 여기서 바꾸고 서버를 다시 시작하면 됩니다. 모델(`LLM_MODEL`)을 바꾸려면 그 모델을 담아 묶음을 다시 만들어야 합니다.

질문을 하나 한 뒤 `ollama ps`의 PROCESSOR 칸이 `100% GPU`면 그래픽카드로 도는 것입니다. `CPU`가 섞여 있으면 그래픽카드 메모리가 부족한 것이고, 그래픽카드가 없는 PC는 `100% CPU`가 정상입니다.

## 7. 새 버전으로 갱신

인터넷 PC에서 1번대로 **새 묶음을 만들어** USB로 옮긴 뒤, 내부망 PC에서 **3번과 같은 명령**을 실행합니다. 프로그램만 새 버전으로 바뀝니다. 이미 있는 모델 조각은 다시 복사하지 않습니다.

갱신해도 다음은 그대로 남습니다: 설정(`C:\ktx\.env`), 자료실에 올린 문서, 위험성평가 자료, 색인, 대화 기록, 만든 보고서·견적·브리핑 기록, 검수 결과.

## 8. 문제 해결

| 증상 | 확인할 것 |
| --- | --- |
| 다른 PC에서 안 열림 | 관리자 PowerShell로 `-OpenFirewall` 실행, 네트워크 프로필이 '공용'이면 '개인'으로 |
| USB 복사 중 실패 | USB가 FAT32임 → exFAT·NTFS로 포맷한 USB 사용 |
| (묶음 만들 때) `git이 필요합니다` | Git for Windows 설치 후 PowerShell 새로 열기 |
| (묶음 만들 때) `모델 파일이 없습니다: C:\Users\...\.ollama\models\manifests\...` | 그 PC의 Ollama가 Windows가 아니라 **WSL(Ubuntu) 안에서** 돌아 모델이 WSL 쪽에 저장됨(개발 PC에 흔함). 확인: `Get-NetTCPConnection -LocalPort 11434 -State Listen \| % { (Get-Process -Id $_.OwningProcess).Name }`가 `wslrelay`면 WSL. 해결: 모델 폴더를 지정해 다시 실행 → `powershell -ExecutionPolicy Bypass -File .\pack.ps1 -OllamaModels "\\wsl.localhost\Ubuntu\usr\share\ollama\.ollama\models" -NoPull` (이미 받은 파일은 건너뜀. 배포판 이름이 Ubuntu가 아니면 `wsl -l -v`로 확인해 바꿈) |
| `서버가 300초 안에 정상 상태가 되지 않았습니다` | 처음엔 모델을 올리느라 느릴 수 있음(그래픽카드 없는 PC는 특히). 1~2분 뒤 브라우저로 다시 접속. 계속 안 되면 `server.log` 끝부분 확인 |
| `Ollama에 모델이 안 보입니다` | 다른 Windows 계정으로 Ollama가 돌고 있지 않은지 확인. 환경변수 `OLLAMA_MODELS`가 있으면 그 폴더를 씀 |
| 화면이 안 열림 | `powershell -ExecutionPolicy Bypass -File C:\ktx\scripts\restart.ps1` |
| 설정·파일을 바꿨는데 그대로임 | 옛 서버가 남아 있음 → `restart.ps1` |
| 안전교육에서 "위험성평가표가 없습니다" | 5번대로 두 파일 올리기 |
| 답이 매우 느림 | 6번의 '답이 느리다면', 0번 ② |
| `Qdrant 이(가) 60초 안에 뜨지 않았습니다` | Visual C++ 런타임 없음 → 0번 ③. 그래도 안 되면 `C:\ktx\tools\qdrant\qdrant.log` 확인, 백신이 막았는지 확인 |
| `Ollama 이(가) 60초 안에 뜨지 않았습니다` / 서버는 떴는데 답을 못 함 | 이미 깔린 Ollama가 오래된 버전 → 0번 ④. 포트 11434를 다른 프로그램이 쓰는지 확인 |
| 디스크가 꽉 차서 복사·설치 실패 | 0번 ⑤: `-InstallDir D:\ktx`, `OLLAMA_MODELS` |
| "스크립트를 실행할 수 없습니다" | 회사 그룹 정책 → 전산 담당자에게 요청 (0번 ⑤) |
| `패키지 설치 실패` | 묶음을 만든 PC와 설치할 PC가 모두 x64인지, 묶음 폴더가 통째로 복사됐는지(`wheels` 폴더) 확인 |
| 브리핑 음성이 기계음 | 고음질 음성(MeloTTS)을 묶지 않아 Windows 음성으로 대신한 것. 정상 동작 |
| "Welcome to Ollama" 창이 뜸 | Ollama를 처음 깔면 뜨는 안내 창. 닫아도 됨 |

문의할 때는 빨간 오류 메시지와 `server.log` 끝 20줄을 함께 보내 주세요.

```powershell
Get-Content C:\ktx\Data\using\server.log -Tail 20
```

## 주의

- 로그인 기능이 없습니다. **인터넷에 공개하지 말고 사내망(또는 이 PC)에서만** 쓰세요.
- `C:\ktx\Data` 폴더와 코레일 자료를 넣은 묶음에는 내부 자료가 있습니다. 외부 메일·클라우드로 보내지 마세요.
