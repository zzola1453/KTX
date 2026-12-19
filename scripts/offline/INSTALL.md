# 코레일챗 설치 — 내부망 PC (인터넷 없는 서버)

인터넷이 안 되는 내부망 PC에 설치하는 방법입니다. **인터넷 되는 PC에서 설치 묶음을 만들어** USB로 옮긴 뒤, 내부망 PC에서 스크립트 하나로 설치합니다. 설치 중에는 인터넷을 쓰지 않고, 질문과 자료는 서버 밖으로 나가지 않습니다.

```
[인터넷 PC] pack.ps1 → ktx-offline-xxxxxxx 폴더 ──USB──▶ [내부망 PC] install.ps1 → C:\ktx
```

> 인터넷 되는 PC 한 대에 그대로 설치해 쓸 거라면 [INSTALL_LOCAL.md](INSTALL_LOCAL.md)를 보세요.
>
> 설치 묶음을 이미 받았다면 3번부터 하면 됩니다(묶음 안의 이 문서는 `설치방법.md`).

## 1. 설치 묶음 만들기 (인터넷 되는 PC)

| 필요한 것 | 확인 | 없으면 |
| --- | --- | --- |
| Windows 10/11 64비트, 인터넷 | | |
| git | `git --version` | `winget install --id Git.Git -e` 후 **PowerShell 새로 열기**. GitHub Desktop만으로는 안 됨 |
| Ollama | `ollama -v` | 없어도 됨. `pack.ps1`이 자동으로 깔고 진행 |
| 디스크 여유 | 약 20GB | 묶음 9~10GB + 작업용 임시 파일 |
| `offline` 폴더 | `pack.ps1`, `install.ps1`, `env.server`가 같이 있는지 | KTX 저장소의 `scripts\offline` 폴더를 통째로 복사. **`env.server`가 빠지면 `qwen2.5:14b`로 묶임** |

KTX 저장소는 없어도 됩니다. `pack.ps1`이 GitHub에서 최신 코드를 받아 묶습니다(코드를 고쳤다면 먼저 push).

```powershell
mkdir C:\ktx-pack
Copy-Item -Recurse "<offline 폴더 위치>" C:\ktx-pack\
cd C:\ktx-pack\offline
powershell -ExecutionPolicy Bypass -File .\pack.ps1
```

인터넷 속도에 따라 15~40분 걸립니다(대부분 모델 약 8GB 다운로드). 마지막에 초록색으로 다음이 나오면 끝입니다.

```
완료: C:\ktx-pack\offline\ktx-offline-xxxxxxx (9.x GB)
```

- 받은 모델 등이 `C:\ktx-pack\offline\ktx-offline-xxxxxxx` 폴더 하나에 모입니다(이 폴더가 "설치 묶음").
- 중간에 멈췄다면 같은 명령을 다시 실행하세요. 이미 받은 파일은 건너뜁니다.
- 그래픽카드 메모리가 8GB 이하인 PC에 깔 거라면, 묶기 전에 `env.server`에서 `EMBED_ON_CPU=true`로 바꿔 두면 편합니다.

## 2. USB로 옮기기

`ktx-offline-xxxxxxx` 폴더를 **통째로** USB에 복사합니다.

- 모델 파일 하나가 6GB를 넘어서 USB는 **exFAT 또는 NTFS**여야 합니다. FAT32면 복사 중 실패합니다(USB 우클릭 → 속성에서 확인).
- 코레일 내부 보안 규정상 USB 반입 절차가 있으면 그에 따르세요.

## 3. 내부망 PC에 설치

**준비**

- [ ] Windows 10 또는 11 (64비트)
- [ ] NVIDIA 그래픽카드와 드라이버 (없으면 CPU로 돌아 매우 느림)
- [ ] 그래픽카드 메모리 확인: 작업 관리자 → 성능 → GPU → "전용 GPU 메모리"
- [ ] 디스크 여유 20GB 이상
- [ ] 관리자 권한은 없어도 됩니다 (다른 PC에서 접속하게 할 때만 필요)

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
- 노란색 `경고:`는 대부분 진행에 문제없습니다. 빨간 글씨로 멈추면 8번을 보세요.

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
4. PowerShell에서 `ollama ps` → PROCESSOR 칸이 `100% GPU`면 좋고, `CPU`가 섞여 있으면 아래 '그래픽카드 메모리가 8GB 이하라면'을 보세요.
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

### 그래픽카드 메모리가 8GB 이하라면

모델 일부가 CPU로 돌아 답이 몇 배 느려집니다. `C:\ktx\.env`에서 다음 줄을 바꾸고 서버를 다시 시작하세요. 그래도 느리면 `LLM_NUM_CTX=8192`를 `4096`으로 줄입니다.

```
EMBED_ON_CPU=true
```

질문을 하나 한 뒤 `ollama ps`의 PROCESSOR 칸이 `100% GPU`면 정상입니다.

## 7. 새 버전으로 갱신

인터넷 PC에서 1번대로 **새 묶음을 만들어** USB로 옮긴 뒤, 내부망 PC에서 **3번과 같은 명령**을 실행합니다. 프로그램만 새 버전으로 바뀝니다. 이미 있는 모델 조각은 다시 복사하지 않습니다.

갱신해도 다음은 그대로 남습니다: 설정(`C:\ktx\.env`), 자료실에 올린 문서, 위험성평가 자료, 색인, 대화 기록, 만든 보고서·견적·브리핑 기록, 검수 결과.

## 8. 문제 해결

| 증상 | 확인할 것 |
| --- | --- |
| 다른 PC에서 안 열림 | 관리자 PowerShell로 `-OpenFirewall` 실행, 네트워크 프로필이 '공용'이면 '개인'으로 |
| USB 복사 중 실패 | USB가 FAT32임 → exFAT·NTFS로 포맷한 USB 사용 |
| (묶음 만들 때) `git이 필요합니다` | Git for Windows 설치 후 PowerShell 새로 열기 |
| `서버가 300초 안에 정상 상태가 되지 않았습니다` | 처음엔 모델을 올리느라 느릴 수 있음. 1~2분 뒤 브라우저로 다시 접속. 계속 안 되면 `server.log` 끝부분 확인 |
| `Ollama에 모델이 안 보입니다` | 다른 Windows 계정으로 Ollama가 돌고 있지 않은지 확인. 환경변수 `OLLAMA_MODELS`가 있으면 그 폴더를 씀 |
| 화면이 안 열림 | `powershell -ExecutionPolicy Bypass -File C:\ktx\scripts\restart.ps1` |
| 설정·파일을 바꿨는데 그대로임 | 옛 서버가 남아 있음 → `restart.ps1` |
| 안전교육에서 "위험성평가표가 없습니다" | 5번대로 두 파일 올리기 |
| 답이 매우 느림 | 6번의 '그래픽카드 메모리가 8GB 이하라면' |
| 브리핑 음성이 기계음 | 고음질 음성(MeloTTS)을 묶지 않아 Windows 음성으로 대신한 것. 정상 동작 |
| "Welcome to Ollama" 창이 뜸 | Ollama를 처음 깔면 뜨는 안내 창. 닫아도 됨 |

문의할 때는 빨간 오류 메시지와 `server.log` 끝 20줄을 함께 보내 주세요.

```powershell
Get-Content C:\ktx\Data\using\server.log -Tail 20
```

## 주의

- 로그인 기능이 없습니다. **인터넷에 공개하지 말고 사내망(또는 이 PC)에서만** 쓰세요.
- `C:\ktx\Data` 폴더와 코레일 자료를 넣은 묶음에는 내부 자료가 있습니다. 외부 메일·클라우드로 보내지 마세요.
