# 내부망(인터넷 없음) Windows 서버에 코레일챗을 설치·갱신한다. pack.ps1이 만든 묶음 폴더 안에서 실행한다.
#   powershell -ExecutionPolicy Bypass -File install.ps1                       # C:\ktx 에 설치 (관리자 권한 불필요)
#   powershell -ExecutionPolicy Bypass -File install.ps1 -InstallDir D:\ktx -OpenFirewall
# 같은 명령을 새 묶음으로 다시 돌리면 갱신이다. .env · .venv · 색인/세션/보고서(Data\using) · 자료실 업로드(Data\raw\uploads)
# · 검수 결과(Data\review\review.json) · 코레일 자료 · Qdrant 저장소(tools\qdrant\storage)는 그대로 둔다.
# 순서: 서버 끄기 → 소스 교체 → 파이썬·패키지 → Qdrant · Ollama · 모델 → .env → (음성) → 색인 → 작업 스케줄러 등록·시작 → /health 확인
param(
    [string]$InstallDir = "C:\ktx",
    [switch]$Reindex,          # 자료가 안 바뀌었어도 전체 다시 색인
    [switch]$NoService,        # 작업 스케줄러에 등록하지 않음 (손으로 scripts\start.ps1 실행)
    [switch]$OpenFirewall,     # 사내망에서 8000번 접속 허용 (관리자 PowerShell 필요)
    [string]$TaskName = "KTX-Server",
    [int]$Port = 8000,         # scripts\start.ps1이 쓰는 포트와 같아야 한다
    [int]$TimeoutSec = 300
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$bundle = $PSScriptRoot
$info = Get-Content (Join-Path $bundle "bundle.json") -Raw -Encoding UTF8 | ConvertFrom-Json
$short = $info.commit.Substring(0, 7)

function Step([string]$msg) { Write-Host "`n== $msg" -ForegroundColor Cyan }

function Invoke-Quiet([scriptblock]$block) {
    # Windows PowerShell 5.1은 $ErrorActionPreference=Stop일 때 외부 명령의 stderr를 돌리기만 해도 예외를 던진다.
    $ErrorActionPreference = "Continue"
    $out = & $block 2>&1 | Out-String
    return @{ code = $LASTEXITCODE; text = $out }
}

function Copy-Tree([string]$src, [string]$dst, [string[]]$opts = @()) {
    robocopy $src $dst /E /NFL /NDL /NJH /NJS /NP /R:2 /W:2 @opts | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "복사 실패: $src → $dst (robocopy $LASTEXITCODE)" }
    $global:LASTEXITCODE = 0
}

function Expand-Nupkg([string]$nupkg, [string]$dest) {
    $tmp = Join-Path $env:TEMP ("ktx-py-" + [guid]::NewGuid())
    Copy-Item $nupkg "$tmp.zip"
    Expand-Archive "$tmp.zip" $tmp
    if (Test-Path $dest) { Remove-Item $dest -Recurse -Force }
    New-Item -ItemType Directory -Force (Split-Path $dest) | Out-Null
    Move-Item (Join-Path $tmp "tools") $dest
    Remove-Item "$tmp.zip"; Remove-Item $tmp -Recurse -Force
}

function Test-Port([int]$p) { [bool](Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue) }

function Wait-Port([int]$p, [int]$sec, [string]$what) {
    $deadline = (Get-Date).AddSeconds($sec)
    while (-not (Test-Port $p)) {
        if ((Get-Date) -gt $deadline) { throw "$what 이(가) ${sec}초 안에 뜨지 않았습니다 (포트 $p)." }
        Start-Sleep 1
    }
}

function Get-Fingerprint {
    # 바뀌면 다시 색인해야 하는 것: 매뉴얼 원본(업로드 제외 — 올릴 때 이미 색인됨) · 색인 코드 · 동의어 사전
    $paths = @("Data\raw", "app\ingest", "Data\synonyms.json") | ForEach-Object { Join-Path $InstallDir $_ } | Where-Object { Test-Path $_ }
    if (-not $paths) { return "" }
    $uploads = Join-Path $InstallDir "Data\raw\uploads"
    $lines = Get-ChildItem $paths -Recurse -File | Where-Object { -not $_.FullName.StartsWith($uploads) -and $_.Extension -ne ".pyc" } |
        Sort-Object FullName | ForEach-Object { "$($_.FullName.Substring($InstallDir.Length))|$((Get-FileHash $_.FullName -Algorithm SHA1).Hash)" }
    return ($lines -join "`n")
}

function Set-EnvLine([string]$path, [string]$key, [string]$value) {
    $lines = @(Get-Content $path -Encoding UTF8)
    $found = $false
    $lines = @($lines | ForEach-Object {
        if ($_ -match "^\s*#?\s*$key\s*=") { if (-not $found) { $found = $true; "$key=$value" } } else { $_ }
    })
    if (-not $found) { $lines += "$key=$value" }
    [IO.File]::WriteAllLines($path, [string[]]$lines, (New-Object Text.UTF8Encoding $false))
}

function Stop-Server {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) { Stop-ScheduledTask -TaskName $TaskName }
    Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
        Where-Object { $_.CommandLine -like "*melo_worker*" -and $_.CommandLine -like "*$InstallDir*" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    $deadline = (Get-Date).AddSeconds(30)
    while (Test-Port $Port) {
        if ((Get-Date) -gt $deadline) { throw "포트 $Port 을(를) 쓰는 프로세스가 꺼지지 않습니다." }
        Start-Sleep 1
    }
}

function Start-Qdrant {
    if (Test-Port 6333) { return }
    $exe = Join-Path $InstallDir "tools\qdrant\qdrant.exe"
    $env:QDRANT__SERVICE__HOST = "127.0.0.1"   # 벡터DB는 이 PC 안에서만 (scripts\start.ps1과 같은 이유)
    $env:QDRANT__TELEMETRY_DISABLED = "true"
    Start-Process $exe -WorkingDirectory (Split-Path $exe) -WindowStyle Hidden -RedirectStandardOutput "$(Split-Path $exe)\qdrant.log"
    Wait-Port 6333 60 "Qdrant"
}

# ── 0. 사전 확인 ──
Write-Host "코레일챗 설치: 커밋 $short → $InstallDir"
if (-not [Environment]::Is64BitOperatingSystem) { throw "64비트 Windows가 필요합니다." }
if (-not (Get-Command nvidia-smi -ErrorAction SilentlyContinue)) {
    Write-Warning "NVIDIA 드라이버(nvidia-smi)가 보이지 않습니다. GPU 없이 CPU로 돌면 답변이 매우 느립니다."
}
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
New-Item -ItemType Directory -Force $InstallDir | Out-Null
$InstallDir = (Resolve-Path $InstallDir).Path.TrimEnd("\")
if ($InstallDir.StartsWith($bundle.TrimEnd("\"))) { throw "설치 폴더를 묶음 폴더 안에 둘 수 없습니다." }
$first = -not (Test-Path (Join-Path $InstallDir "app"))
$oldVersion = if (Test-Path "$InstallDir\VERSION") { (Get-Content "$InstallDir\VERSION" -Raw).Trim() } else { "" }
if ($oldVersion) { Write-Host "현재 버전: $($oldVersion.Substring(0, [Math]::Min(7, $oldVersion.Length)))" }

# ── 1. 서버 끄기 ──
Step "서버 끄기"
Stop-Server
Get-Process qdrant -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$InstallDir\*" } | Stop-Process -Force
Start-Sleep 1

# ── 2. 소스 교체 ──
Step "소스 ($short)"
$before = Get-Fingerprint
$src = Join-Path $env:TEMP "ktx-src-$short"
Remove-Item $src -Recurse -Force -ErrorAction SilentlyContinue
Expand-Archive (Join-Path $bundle "src.zip") $src
# /MIR: 새 버전에서 지운 파일도 지운다. 서버에서 생긴 것들은 제외(/XD /XF)해 그대로 둔다.
$keepDirs = @(".venv", ".venv-tts", "tools", "ktx_maint_bot.egg-info", "Data\using", "Data\코레일 자료", "Data\raw\uploads") | ForEach-Object { Join-Path $InstallDir $_ }
$keepFiles = @(".env", "VERSION") | ForEach-Object { Join-Path $InstallDir $_ }
if (Test-Path "$InstallDir\Data\review\review.json") { $keepFiles += "$InstallDir\Data\review\review.json" }  # 직원 검수 결과
Copy-Tree $src $InstallDir (@("/MIR", "/XD") + $keepDirs + @("/XF") + $keepFiles)
Remove-Item $src -Recurse -Force
Set-Content "$InstallDir\VERSION" $info.commit -Encoding ASCII

# ── 3. 파이썬 + 패키지 ──
Step "파이썬 $($info.python) · 패키지"
$pyDir = Join-Path $InstallDir "tools\python"
$pyExe = Join-Path $pyDir "python.exe"
$have = if (Test-Path $pyExe) { (Invoke-Quiet { & $pyExe -c "import platform; print(platform.python_version())" }).text.Trim() } else { "" }
$venv = Join-Path $InstallDir ".venv"
if ($have -ne $info.python) {
    Write-Host "  파이썬 설치 ($($info.python))"
    Expand-Nupkg (Join-Path $bundle "installers\python-$($info.python).nupkg") $pyDir
    if ($have -and (($have -split "\.")[0..1] -join ".") -ne (($info.python -split "\.")[0..1] -join ".")) {
        Write-Host "  파이썬 버전이 바뀌어 .venv를 새로 만듭니다."
        Remove-Item $venv -Recurse -Force -ErrorAction SilentlyContinue
    }
}
$wheels = Join-Path $bundle "wheels"
$vpy = Join-Path $venv "Scripts\python.exe"
if (-not (Test-Path $vpy)) {
    & $pyExe -m venv --without-pip $venv
    if ($LASTEXITCODE) { throw "venv 만들기 실패" }
}
if ((Invoke-Quiet { & $vpy -m pip --version }).code) {
    # ensurepip에 기대지 않고 묶음의 pip wheel로 pip을 깐다 (nuget 파이썬에 ensurepip이 없을 수 있음).
    # '<whl>\pip'로 실행하면 Windows에서 pip이 실행 이름(sys.argv[0]='pip')을 보고 자기 자신을 고친다며 거절한다 → -c로 wheel을 import해 실행
    $pipWhl = Get-ChildItem "$wheels\pip-*.whl" | Select-Object -First 1
    & $vpy -c "import sys; sys.path.insert(0, sys.argv[1]); from pip._internal.cli.main import main; sys.exit(main(sys.argv[2:]))" $pipWhl.FullName install --no-index --find-links $wheels --no-warn-script-location pip
    if ($LASTEXITCODE) { throw "pip 설치 실패" }
}
Push-Location $InstallDir
try {
    & $vpy -m pip install --no-index --find-links $wheels --no-warn-script-location -e ".[$($info.extras)]"
    if ($LASTEXITCODE) { throw "패키지 설치 실패 (묶음의 wheels 폴더 확인)" }
} finally { Pop-Location }

# ── 4. Qdrant ──
Step "Qdrant $($info.qdrant)"
New-Item -ItemType Directory -Force "$InstallDir\tools\qdrant" | Out-Null
Copy-Item (Join-Path $bundle "tools\qdrant\*") "$InstallDir\tools\qdrant" -Recurse -Force   # 저장소(storage)는 건드리지 않음
Start-Qdrant

# ── 5. Ollama + 모델 ──
Step "Ollama · 모델"
$ollama = (Get-Command ollama -ErrorAction SilentlyContinue).Source
if (-not $ollama) { $ollama = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe" }
if (-not (Test-Path $ollama) -and -not (Test-Port 11434)) {
    Write-Host "  Ollama 설치"
    $p = Start-Process (Join-Path $bundle "installers\OllamaSetup.exe") -ArgumentList "/VERYSILENT", "/NORESTART", "/SUPPRESSMSGBOXES", "/SP-" -PassThru
    # -Wait는 설치 프로그램이 띄운 Ollama 앱(계속 떠 있음)까지 기다려 멈춘다 → 설치 프로그램 자체만 기다린다
    $null = $p.Handle; $p.WaitForExit()
    if ($p.ExitCode) { throw "Ollama 설치 실패 (종료 코드 $($p.ExitCode))" }
    # 설치 프로그램이 띄운 Ollama 앱(환영 창·트레이)은 닫는다. 서버는 아래에서 창 없이 'ollama serve'로 띄움
    $odir = Join-Path $env:LOCALAPPDATA "Programs\Ollama"
    Start-Sleep 2
    Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($odir, [StringComparison]::OrdinalIgnoreCase) -and (Split-Path -Leaf $_.Path) -ne "ollama.exe" } | Stop-Process -Force -ErrorAction SilentlyContinue
    # 로그온 때 Ollama 앱이 다시 뜨지 않게 시작프로그램 바로가기를 지운다 (서버는 작업 스케줄러의 start.ps1이 'ollama serve'로 띄움)
    Remove-Item (Join-Path ([Environment]::GetFolderPath("Startup")) "Ollama.lnk") -ErrorAction SilentlyContinue
}
$modelsDir = [Environment]::GetEnvironmentVariable("OLLAMA_MODELS", "User")
if (-not $modelsDir) { $modelsDir = [Environment]::GetEnvironmentVariable("OLLAMA_MODELS", "Machine") }
if (-not $modelsDir) { $modelsDir = Join-Path $env:USERPROFILE ".ollama\models" }
Write-Host "  모델 복사 → $modelsDir (이미 있는 조각은 건너뜀)"
Copy-Tree (Join-Path $bundle "ollama-models\blobs") "$modelsDir\blobs" @("/XC", "/XN", "/XO")
Copy-Tree (Join-Path $bundle "ollama-models\manifests") "$modelsDir\manifests"
if (-not (Test-Port 11434)) {
    if (-not (Test-Path $ollama)) { throw "Ollama 실행 파일을 찾지 못했습니다: $ollama" }
    Start-Process $ollama -ArgumentList "serve" -WindowStyle Hidden
    Wait-Port 11434 60 "Ollama"
}
$tags = (Invoke-RestMethod "http://127.0.0.1:11434/api/tags" -TimeoutSec 30).models | ForEach-Object { $_.name }
foreach ($m in $info.models) {
    $full = if ($m -like "*:*") { $m } else { "${m}:latest" }
    if ($tags -notcontains $full -and $tags -notcontains $m) { throw "Ollama에 모델이 안 보입니다: $m (Ollama가 다른 모델 폴더를 쓰는지 확인: OLLAMA_MODELS)" }
}
Write-Host "  모델 확인: $($info.models -join ', ')"

# ── 6. .env ──
Step ".env"
$envPath = Join-Path $InstallDir ".env"
$hasTts = [bool]$info.tts_python
if (-not (Test-Path $envPath)) {
    Copy-Item (Join-Path $bundle "env.bundle") $envPath
    Set-EnvLine $envPath "TTS_ENGINE" $(if ($hasTts) { "melo" } else { "sapi" })   # typecast는 인터넷이 필요해 내부망 불가
    Write-Host "  새로 만듦: $envPath (모델·GPU 설정을 고치면 서버를 다시 시작)"
} else {
    Write-Host "  기존 .env 유지"
}
$envText = Get-Content $envPath -Raw -Encoding UTF8
if ($envText -match '(?m)^\s*TTS_ENGINE\s*=\s*typecast') { Write-Warning ".env의 TTS_ENGINE=typecast는 인터넷이 필요합니다. 내부망에서는 Windows 음성으로 대신합니다." }
foreach ($m in [regex]::Matches($envText, '(?m)^\s*(?:LLM|EMBED|BRIEFING_VLM|BRIEFING_LLM|VLM)_MODEL\s*=\s*(\S+)')) {
    $name = $m.Groups[1].Value
    $full = if ($name -like "*:*") { $name } else { "${name}:latest" }
    if ($tags -notcontains $full -and $tags -notcontains $name) { Write-Warning ".env의 모델 '$name'이(가) Ollama에 없습니다. 묶음을 만들 때 -Models에 넣으세요." }
}

# ── 7. (선택) 음성 전용 환경 ──
if ($hasTts) {
    Step "MeloTTS 음성 환경 (파이썬 $($info.tts_python))"
    $ttsPyDir = Join-Path $InstallDir "tools\python-tts"
    $ttsVenv = Join-Path $InstallDir ".venv-tts"
    Expand-Nupkg (Join-Path $bundle "installers\python-$($info.tts_python).nupkg") $ttsPyDir
    Copy-Tree (Join-Path $bundle "tts\venv") $ttsVenv @("/MIR")
    # venv를 옮기면 기반 파이썬 경로(home)만 이 PC 것으로 바꾸면 된다
    $cfg = Join-Path $ttsVenv "pyvenv.cfg"
    $lines = Get-Content $cfg | ForEach-Object {
        if ($_ -match '^\s*home\s*=') { "home = $ttsPyDir" }
        elseif ($_ -match '^\s*executable\s*=') { "executable = $ttsPyDir\python.exe" }
        elseif ($_ -match '^\s*command\s*=') { "command = $ttsPyDir\python.exe -m venv $ttsVenv" }
        else { $_ }
    }
    [IO.File]::WriteAllLines($cfg, [string[]]$lines, (New-Object Text.UTF8Encoding $false))
    $hub = if ($env:HF_HOME) { Join-Path $env:HF_HOME "hub" } else { Join-Path $env:USERPROFILE ".cache\huggingface\hub" }
    Copy-Tree (Join-Path $bundle "tts\hf-hub") $hub
    if (Test-Path (Join-Path $bundle "tts\nltk_data")) { Copy-Tree (Join-Path $bundle "tts\nltk_data") "$env:APPDATA\nltk_data" }
    $r = Invoke-Quiet { & "$ttsVenv\Scripts\python.exe" -c "import melo.api; print('ok')" }
    if ($r.code) { Write-Warning "MeloTTS를 불러오지 못해 Windows 음성으로 대신합니다:`n$($r.text)" } else { Write-Host "  MeloTTS 준비 완료" }
}

# ── 8. 코레일 자료 ──
if (Test-Path (Join-Path $bundle "korail")) {
    Step "코레일 자료"
    Copy-Tree (Join-Path $bundle "korail") (Join-Path $InstallDir "Data\코레일 자료")
}

# ── 9. 색인 ──
$after = Get-Fingerprint
$chunks = Join-Path $InstallDir "Data\using\chunks.jsonl"
if ($Reindex -or $first -or -not (Test-Path $chunks) -or $before -ne $after) {
    Step "색인 (자료 양에 따라 수 분)"
    Push-Location $InstallDir
    try {
        & $vpy scripts\ingest.py
        if ($LASTEXITCODE) { throw "색인 실패" }
    } finally { Pop-Location }
} else {
    Write-Host "`n자료·색인 코드가 그대로라 다시 색인하지 않습니다 (-Reindex로 강제)."
}

# ── 10. 서버 등록·시작 ──
if ($NoService) {
    Write-Host "`n서버 실행: powershell -ExecutionPolicy Bypass -File $InstallDir\scripts\start.ps1"
} else {
    Step "작업 스케줄러 등록 · 서버 시작"
    & (Join-Path $InstallDir "scripts\deploy\install_service.ps1") -TaskName $TaskName
    Start-ScheduledTask -TaskName $TaskName
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    $ok = $false
    while ((Get-Date) -lt $deadline) {
        try {
            $h = Invoke-RestMethod "http://127.0.0.1:$Port/health" -TimeoutSec 10
            if ($h.qdrant -eq "ok" -and $h.ollama -eq "ok" -and $h.commit -eq $short) { $ok = $true; break }
        } catch { }
        Start-Sleep 3
    }
    if (-not $ok) { throw "서버가 ${TimeoutSec}초 안에 정상 상태가 되지 않았습니다. 로그: $InstallDir\Data\using\server.log" }
    $h | ConvertTo-Json -Compress | Write-Host
}

# ── 11. 방화벽 ──
if ($OpenFirewall) {
    if (-not $isAdmin) {
        Write-Warning "방화벽을 열려면 관리자 PowerShell에서 다시 실행하세요 (-OpenFirewall)."
    } elseif (-not (Get-NetFirewallRule -DisplayName "KTX 코레일챗 $Port" -ErrorAction SilentlyContinue)) {
        New-NetFirewallRule -DisplayName "KTX 코레일챗 $Port" -Direction Inbound -Protocol TCP -LocalPort $Port -Action Allow -Profile Domain, Private | Out-Null
        Write-Host "방화벽: TCP $Port 허용 (도메인·개인 네트워크)"
    }
}

$ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" } | ForEach-Object { $_.IPAddress }
Write-Host "`n설치 완료: $short" -ForegroundColor Green
Write-Host "  이 PC: http://127.0.0.1:$Port/"
foreach ($ip in $ips) { Write-Host "  사내망: http://${ip}:$Port/" }
if (-not $OpenFirewall) { Write-Host "  다른 PC에서 안 열리면 관리자 PowerShell로 다시 실행: install.ps1 -OpenFirewall" }
