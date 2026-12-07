# 팀 GPU PC 배포: 배포 폴더를 새 커밋으로 바꾸고 서버(작업 스케줄러 'KTX-Server')를 다시 띄운 뒤 /health로 확인한다.
# 실패하면 이전 커밋으로 되돌리고 다시 띄운다. GitHub Actions(self-hosted runner)가 부르며, 손으로 돌려도 된다:
#   powershell -ExecutionPolicy Bypass -File scripts\deploy\deploy.ps1 -DeployDir C:\ktx -Source C:\ktx-src -Sha <커밋>
# .env, .venv, Data/using(색인·세션), Data/코레일 자료 는 git이 무시하는 파일이라 reset으로 지워지지 않는다.
param(
    [Parameter(Mandatory)][string]$DeployDir,
    [Parameter(Mandatory)][string]$Source,   # 새 커밋이 있는 저장소 (runner가 checkout한 폴더)
    [Parameter(Mandatory)][string]$Sha,
    [string]$Extras = "briefing",            # pip extras
    [string]$TaskName = "KTX-Server",
    [int]$Port = 8000,
    [int]$TimeoutSec = 300                   # warm-up(모델 올리기)까지 기다리는 시간
)
$ErrorActionPreference = "Stop"

function Invoke-Git {
    git -C $DeployDir @args
    if ($LASTEXITCODE) { throw "git $args 실패 (종료 코드 $LASTEXITCODE)" }
}

function Stop-Server {
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
    # 브리핑 음성 작업 프로세스(melo_worker)는 서버의 자식이라 서버만 끄면 남는다. 이 배포 폴더 것만 끈다.
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
        Where-Object { $_.CommandLine -like "*melo_worker*" -and $_.CommandLine -like "*$DeployDir*" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    $deadline = (Get-Date).AddSeconds(30)
    while (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
        if ((Get-Date) -gt $deadline) { throw "포트 $Port 을(를) 쓰는 프로세스가 꺼지지 않습니다." }
        Start-Sleep 1
    }
}

function Wait-Healthy([string]$expect) {
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        try {
            $h = Invoke-RestMethod "http://127.0.0.1:$Port/health" -TimeoutSec 10
            if ($h.qdrant -eq "ok" -and $h.ollama -eq "ok" -and $h.commit -and $expect.StartsWith($h.commit)) {
                $h | ConvertTo-Json -Compress | Write-Host
                return $true
            }
        } catch { }
        Start-Sleep 3
    }
    return $false
}

function Install-Deps {
    Push-Location $DeployDir
    try {
        & $py -m pip install -q -e ".[$Extras]"
        if ($LASTEXITCODE) { throw "pip install 실패" }
    } finally { Pop-Location }
}

# ── 사전 확인 ──
if (-not (Test-Path (Join-Path $DeployDir ".git"))) { throw "배포 폴더가 git 저장소가 아닙니다: $DeployDir (docs/DEPLOY.md 처음 설정 참고)" }
$py = Join-Path $DeployDir ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "배포 폴더에 .venv가 없습니다: $py" }
if (-not (Test-Path (Join-Path $DeployDir ".env"))) { throw "배포 폴더에 .env가 없습니다." }
if (-not (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue)) { throw "작업 스케줄러에 '$TaskName'이 없습니다. scripts\deploy\install_service.ps1 을 먼저 실행하세요." }
$dirty = git -C $DeployDir status --porcelain --untracked-files=no
if ($dirty) { throw "배포 폴더에 커밋하지 않은 수정이 있어 덮어쓰지 않습니다:`n$dirty" }

$old = (git -C $DeployDir rev-parse HEAD).Trim()
Write-Host "배포: $($old.Substring(0,7)) → $($Sha.Substring(0,7))"
Invoke-Git fetch --quiet $Source $Sha
$changed = @(git -C $DeployDir diff --name-only $old $Sha)

# ── 교체 ──
Stop-Server
Invoke-Git reset --hard --quiet $Sha
try {
    if ($changed -contains "pyproject.toml") { Write-Host "의존성 변경 → pip install"; Install-Deps }
    Start-ScheduledTask -TaskName $TaskName
    if (-not (Wait-Healthy $Sha)) { throw "서버가 ${TimeoutSec}초 안에 정상 상태가 되지 않았습니다 (로그: Data\using\server.log)" }
} catch {
    Write-Host "::error::$_"
    Write-Host "이전 커밋 $($old.Substring(0,7))(으)로 되돌립니다."
    Stop-Server
    Invoke-Git reset --hard --quiet $old
    if ($changed -contains "pyproject.toml") { Install-Deps }
    Start-ScheduledTask -TaskName $TaskName
    if (Wait-Healthy $old) { Write-Host "되돌리기 완료" } else { Write-Host "::error::되돌린 버전도 뜨지 않습니다. 서버 PC를 확인하세요." }
    exit 1
}

# 매뉴얼·색인 코드가 바뀌었으면 다시 색인한다 (/ingest는 localhost에서만 허용).
if ($changed | Where-Object { $_ -like "Data/raw/*" -or $_ -like "app/ingest/*" -or $_ -eq "Data/synonyms.json" }) {
    Write-Host "자료·색인 코드 변경 → 재색인"
    $r = Invoke-RestMethod -Method Post "http://127.0.0.1:$Port/ingest" -TimeoutSec 1800
    $r | ConvertTo-Json -Compress | Write-Host
}
Write-Host "배포 완료: $($Sha.Substring(0,7))"
