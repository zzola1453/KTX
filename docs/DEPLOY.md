# CI · 배포 (팀 GPU PC)

[README로 돌아가기](../README.md)

> **현재 배포는 꺼져 있습니다.** 테스트·보안 검사만 돕니다. 배포는 저장소 변수 `KTX_DEPLOY_DIR`을 등록해야 켜지며(아래 4번), 그 전에는 건너뜁니다.
> 서버가 팀 PC의 포트를 쓰므로 같은 망 밖(다른 장소·LTE)에서는 접속되지 않습니다. 바깥 접속이 필요해지면 Tailscale Funnel 같은 터널을 쓰되,
> **먼저 접속 비밀번호를 넣고 `/ingest`를 관리자 토큰으로 바꿔야 합니다.** Funnel을 거친 요청은 서버에 127.0.0.1로 보여서 지금의 localhost 검사(`app/main.py`의 `/ingest`)가 통과되기 때문입니다.

`.github/workflows/ci.yml`이 하는 일:

| 작업 | 언제 | 어디서 | 내용 |
| --- | --- | --- | --- |
| 테스트 | 모든 푸시·PR | GitHub 러너 (ubuntu) | `pip install -e ".[dev,briefing]"` → `pytest` (외부 서비스 불필요) |
| 보안 검사 | 모든 푸시·PR | GitHub 러너 (ubuntu) | 코레일 실자료·`.env`·DB·hwp·색인 결과가 추적되면 실패, gitleaks로 비밀값 검사 |
| 배포 | `main` 푸시, 위 둘 통과 후 | 팀 GPU PC (self-hosted runner) | `scripts/deploy/deploy.ps1` |

배포 스크립트 순서: 배포 폴더에 새 커밋 받기 → 서버 끄기 → `git reset --hard` → (`pyproject.toml`이 바뀌면) `pip install` → 서버 켜기 → `/health`에서 Qdrant·Ollama가 ok이고 `commit`이 새 커밋인지 확인 → (`Data/raw`·`app/ingest`·`Data/synonyms.json`이 바뀌면) `/ingest`로 재색인.
확인에 실패하면 이전 커밋으로 되돌리고 다시 띄운 뒤 작업을 실패로 표시합니다.

## 처음 설정 (GPU PC에서 한 번)

### 1. 배포 폴더 만들기

개발용 작업 폴더와 **따로** 둡니다. 배포가 `git reset --hard`를 하기 때문에, 개발 폴더를 쓰면 작업 중인 수정이 사라집니다.

```powershell
git clone https://github.com/zzola1453/KTX.git C:\ktx
cd C:\ktx
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[briefing]"
copy <개발 폴더>\.env .env                       # 모델·주소 설정
# 브리핑을 쓰면: <개발 폴더>\Data\코레일 자료  →  C:\ktx\Data\코레일 자료  복사 (git에 없음)
# 음성(MeloTTS)을 쓰면: powershell -ExecutionPolicy Bypass -File scripts\setup_tts.ps1
docker compose up -d
.venv\Scripts\python scripts\ingest.py           # 첫 색인
```

`.env`, `.venv`, `Data/using/`(색인·세션·보고서), `Data/코레일 자료/`는 git이 무시하는 파일이라 배포할 때 지워지지 않습니다.

### 2. 서버를 작업 스케줄러에 등록

```powershell
cd C:\ktx
powershell -ExecutionPolicy Bypass -File scripts\deploy\install_service.ps1
Start-ScheduledTask -TaskName KTX-Server
curl.exe http://127.0.0.1:8000/health            # "commit"이 보이면 정상
```

- 로그온할 때 자동으로 뜨고, 로그는 `C:\ktx\Data\using\server.log`에 남습니다.
- 서버는 **포트 8000**을 씁니다. 같은 PC에서 개발 서버도 띄운다면 개발 서버는 `--port 8001`처럼 다른 포트를 쓰세요(배포 스크립트는 8000을 쓰는 프로세스를 끕니다).

### 3. self-hosted runner 설치

1. GitHub 저장소 → Settings → Actions → Runners → **New self-hosted runner** → Windows를 고르고, 나오는 명령을 PowerShell에서 실행합니다(러너 폴더는 `C:\actions-runner`처럼 배포 폴더 밖에 둡니다).
2. `config.cmd`에서 라벨을 물으면 **`ktx`**를 입력합니다(`self-hosted`, `windows`는 자동으로 붙음).
3. 러너는 **서버를 띄운 사용자 계정으로** 돌아야 합니다. 작업 스케줄러 작업, Docker Desktop, Ollama가 그 사용자 세션에 있기 때문입니다.
   - 간단한 방법: 로그온한 상태에서 `run.cmd`를 띄워 둡니다.
   - 서비스로 돌린다면 설정 중 서비스 계정을 물을 때 기본값(NETWORK SERVICE) 대신 본인 계정을 넣습니다.

### 4. 저장소 변수 등록

GitHub 저장소 → Settings → Secrets and variables → Actions → **Variables** → `KTX_DEPLOY_DIR` = `C:\ktx`

### 5. (권장) main 보호

Settings → Branches → `main`에 규칙을 추가하고 '테스트', '보안 검사' 통과를 필수로 지정합니다.

## 운영

| 할 일 | 방법 |
| --- | --- |
| 배포 | `main`에 병합(푸시)하면 자동. 진행 상황은 Actions 탭 |
| 손으로 다시 배포 | Actions → CI · 배포 → Run workflow (main) |
| 서버 재시작 | `Stop-ScheduledTask KTX-Server; Start-ScheduledTask KTX-Server` (포트가 안 비면 `deploy.ps1`처럼 8000 프로세스 종료) |
| 로그 | `C:\ktx\Data\using\server.log` |
| 접속 | 같은 망에서 `http://<GPU PC IP>:8000/` (방화벽에서 8000 허용). 인증이 없으므로 외부 공개 링크로 열지 않습니다 |

## 주의

- 러너가 있는 PC에는 코레일 실자료가 있습니다. 배포 작업은 `main` 푸시에서만 돌게 되어 있으니, 다른 이벤트(PR 등)로 self-hosted 작업이 돌게 바꾸지 마세요.
- 저장소를 public으로 바꾸면 self-hosted runner를 먼저 제거하세요(포크 PR이 러너 PC에서 코드를 실행할 수 있음).
- PC가 꺼져 있으면 배포 작업은 러너가 다시 연결될 때까지 대기합니다.
