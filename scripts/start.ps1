# 코레일챗 서버 실행 (Windows). 사내망의 다른 PC에서 http://<이 PC IP>:8000/ 으로 접속한다.
#   powershell -ExecutionPolicy Bypass -File scripts\start.ps1
# Qdrant가 안 떠 있으면 tools\qdrant\qdrant.exe(오프라인 설치, scripts\offline) → Docker(docker compose)
# → %LOCALAPPDATA%\qdrant\qdrant.exe 순서로 띄운다. Ollama가 안 떠 있으면 'ollama serve'를 띄운다.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot)

if (-not (Get-NetTCPConnection -LocalPort 11434 -State Listen -ErrorAction SilentlyContinue)) {
    $ollama = (Get-Command ollama -ErrorAction SilentlyContinue).Source
    if (-not $ollama) { $ollama = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe" }
    if (Test-Path $ollama) {
        Start-Process $ollama -ArgumentList "serve" -WindowStyle Hidden
    } else {
        Write-Warning "Ollama가 없습니다. 서버는 뜨지만 질문에 답하지 못합니다."  # WSL의 Ollama는 Windows에서 포트만 보임
    }
}

if (-not (Get-NetTCPConnection -LocalPort 6333 -State Listen -ErrorAction SilentlyContinue)) {
    $exe = Join-Path $env:LOCALAPPDATA "qdrant\qdrant.exe"
    $bundled = Join-Path (Get-Location) "tools\qdrant\qdrant.exe"
    if (Test-Path $bundled) { $exe = $bundled }
    if ($exe -ne $bundled -and (Get-Command docker -ErrorAction SilentlyContinue)) {
        docker compose up -d
    } elseif (Test-Path $exe) {
        # 벡터DB는 이 PC 안에서만 쓰므로 외부에 열지 않는다.
        # -RedirectStandardOutput이 없으면 Start-Process가 ShellExecute로 띄워 이 환경변수가 전달되지 않는다(0.0.0.0으로 열림).
        $env:QDRANT__SERVICE__HOST = "127.0.0.1"
        $dir = Split-Path $exe
        Start-Process $exe -WorkingDirectory $dir -WindowStyle Hidden -RedirectStandardOutput "$dir\qdrant.log"
    } else {
        throw "Qdrant가 없습니다. Docker Desktop을 설치하거나 qdrant.exe를 $exe 에 두세요."
    }
    while (-not (Get-NetTCPConnection -LocalPort 6333 -State Listen -ErrorAction SilentlyContinue)) { Start-Sleep 1 }
}

# 작업 스케줄러(scripts\deploy\install_service.ps1)로 띄울 때는 venv가 활성화돼 있지 않으므로 .venv의 uvicorn을 먼저 쓴다.
$uvicorn = Join-Path (Get-Location) ".venv\Scripts\uvicorn.exe"
if (-not (Test-Path $uvicorn)) { $uvicorn = "uvicorn" }
& $uvicorn app.main:app --host 0.0.0.0 --port 8000
