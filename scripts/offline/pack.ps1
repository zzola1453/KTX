# 내부망(인터넷 없음) Windows 서버에 옮길 오프라인 설치 묶음을 만든다. 인터넷이 되는 Windows PC에서 실행한다.
#   powershell -ExecutionPolicy Bypass -File scripts\offline\pack.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\offline\pack.ps1 -EnvFile .env -WithTts -KorailData "Data\코레일 자료"
# 저장소 없이 이 offline 폴더만 복사해 실행해도 된다: 그때는 GitHub에서 저장소를 임시 폴더로 받아 묶고(git·인터넷 필요),
# 묶음은 실행한 위치에 ktx-offline-<커밋>으로 만든다. -EnvFile·-Out 등의 상대 경로도 실행한 위치 기준.
# 만들어진 폴더(dist\ktx-offline-<커밋>)를 통째로 USB·내부 공유폴더로 옮기고, 서버에서 그 안의 install.ps1을 실행한다.
# 모델 파일이 4GB를 넘으므로 USB는 exFAT·NTFS여야 한다(FAT32 불가). 자세한 순서는 docs/OFFLINE.md.
#
# 묶음에 들어가는 것: 소스(git 커밋 기준, 커밋 안 한 수정은 빠짐) · 파이썬(nuget 패키지, 설치 프로그램 없이 압축만 풂)
#   · 파이썬 패키지 wheel · Qdrant 실행 파일 · Ollama 설치 파일 · Ollama 모델 파일 · (선택) 음성 전용 환경 · (선택) 코레일 자료
param(
    [string]$Ref = "HEAD",
    [string]$Repo = "https://github.com/zzola1453/KTX.git",   # offline 폴더만 있을 때 받을 저장소
    [string]$Out = "",                        # 기본: dist\ktx-offline-<커밋 7자리>
    [string]$EnvFile = "",                    # 서버에 처음 깔 .env. 없으면 옆의 env.server, 그것도 없으면 .env.example. 모델 이름도 여기서 읽는다
    [string[]]$Models = @(),                  # 직접 지정하면 .env 대신 이 목록 (예: bge-m3,qwen2.5:7b,qwen3.5:9b)
    [string]$Extras = "briefing",             # pip extras (서버에서 쓸 기능)
    [string]$PythonVersion = "3.12.10",
    [string]$QdrantVersion = "",              # 기본: docker-compose.yml의 qdrant 이미지 태그
    [string]$OllamaModels = "",               # 모델 폴더. 기본: $env:OLLAMA_MODELS 또는 %USERPROFILE%\.ollama\models
    [switch]$NoPull,                          # ollama pull 생략 (이미 받아 둔 모델만 담음)
    [switch]$WithTts,                         # MeloTTS 음성 전용 환경(.venv-tts, scripts\setup_tts.ps1로 만든 것)까지 담음
    [string]$KorailData = ""                  # 브리핑용 코레일 자료 폴더 (git에 없음, 개인 연락처 포함 — 묶음 취급 주의)
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"      # Windows PowerShell 5.1은 진행 막대 때문에 다운로드가 수십 배 느려진다
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$startDir = (Get-Location).Path
$root = Split-Path (Split-Path $PSScriptRoot)
$clone = ""
if (-not (Test-Path (Join-Path $root "pyproject.toml")) -or -not (Test-Path (Join-Path $root ".git"))) {
    # offline 폴더만 따로 복사해 실행한 경우: 저장소를 임시 폴더에 받아 그것으로 묶는다
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) { throw "git이 필요합니다 (https://git-scm.com 에서 설치)." }
    $clone = Join-Path $env:TEMP ("ktx-src-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
    Write-Host "저장소가 옆에 없어 받습니다: $Repo"
    git clone --quiet $Repo $clone
    if ($LASTEXITCODE) { throw "git clone 실패: $Repo (인터넷 연결·주소 확인)" }
    if ($Ref -ne "HEAD") {
        git -C $clone checkout --quiet $Ref
        if ($LASTEXITCODE) { throw "커밋·브랜치를 찾을 수 없습니다: $Ref" }
    }
    # 사용자가 준 상대 경로는 실행한 위치 기준으로 (아래에서 작업 위치가 임시 저장소로 바뀜)
    foreach ($n in "Out", "EnvFile", "KorailData", "OllamaModels") {
        $v = Get-Variable $n -ValueOnly
        if ($v -and -not [IO.Path]::IsPathRooted($v)) { Set-Variable $n (Join-Path $startDir $v) }
    }
    $root = $clone
}
Set-Location $root

function Step([string]$msg) { Write-Host "`n== $msg" -ForegroundColor Cyan }

function Invoke-Quiet([scriptblock]$block) {
    # Windows PowerShell 5.1은 $ErrorActionPreference=Stop일 때 외부 명령의 stderr를 돌리기만 해도 예외를 던진다.
    $ErrorActionPreference = "Continue"
    $out = & $block 2>&1 | Out-String
    return @{ code = $LASTEXITCODE; text = $out }
}

function Get-File([string]$url, [string]$dest) {
    if (Test-Path $dest) { Write-Host "  이미 있음: $(Split-Path -Leaf $dest)"; return }
    Write-Host "  받는 중: $url"
    $tmp = "$dest.part"
    Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $tmp
    Move-Item $tmp $dest -Force
}

function Copy-Tree([string]$src, [string]$dst, [string[]]$opts = @()) {
    robocopy $src $dst /E /NFL /NDL /NJH /NJS /NP /R:2 /W:2 @opts | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "복사 실패: $src → $dst (robocopy $LASTEXITCODE)" }
    $global:LASTEXITCODE = 0
}

function Expand-Nupkg([string]$nupkg, [string]$dest) {
    # nuget 'python' 패키지는 zip이고 tools\ 아래가 완전한 파이썬이다 (레지스트리·관리자 권한 불필요).
    $tmp = Join-Path $env:TEMP ("ktx-py-" + [guid]::NewGuid())
    Copy-Item $nupkg "$tmp.zip"
    Expand-Archive "$tmp.zip" $tmp
    Move-Item (Join-Path $tmp "tools") $dest
    Remove-Item "$tmp.zip"; Remove-Item $tmp -Recurse -Force
}

function Read-EnvFile([string]$path) {
    $map = @{}
    foreach ($line in Get-Content $path -Encoding UTF8) {
        if ($line -match '^\s*([A-Z_]+)\s*=\s*(.*?)\s*$') { $map[$Matches[1]] = $Matches[2] }
    }
    return $map
}

function Test-Ollama {
    try { Invoke-RestMethod "http://127.0.0.1:11434/api/version" -TimeoutSec 3 | Out-Null; return $true } catch { return $false }
}

function Find-Ollama {
    $c = Get-Command ollama -ErrorAction SilentlyContinue
    if ($c) { return $c.Source }
    $p = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"
    if (Test-Path $p) { return $p }
    return ""
}

function Get-ManifestPath([string]$modelsDir, [string]$model) {
    # ollama 모델 이름 → manifests 경로. qwen2.5:7b → registry.ollama.ai\library\qwen2.5\7b
    $name, $tag = $model -split ":", 2
    if (-not $tag) { $tag = "latest" }
    $parts = @($name -split "/")
    if ($parts.Count -eq 1) { $parts = @("registry.ollama.ai", "library") + $parts }
    elseif ($parts.Count -eq 2) { $parts = @("registry.ollama.ai") + $parts }
    return Join-Path $modelsDir ((@("manifests") + $parts + @($tag)) -join "\")
}

# ── 사전 확인 ──
if (-not (Get-Command git -ErrorAction SilentlyContinue)) { throw "git이 필요합니다." }
$sha = (git rev-parse $Ref).Trim()
if ($LASTEXITCODE) { throw "커밋을 찾을 수 없습니다: $Ref" }
$short = $sha.Substring(0, 7)
if (git status --porcelain --untracked-files=no) { Write-Warning "커밋하지 않은 수정은 묶음에 들어가지 않습니다 ($short 기준)." }
if (-not $Out) {
    $base = if ($clone) { $startDir } else { Join-Path $root "dist" }
    $Out = Join-Path $base "ktx-offline-$short"
}
New-Item -ItemType Directory -Force $Out, "$Out\installers", "$Out\wheels", "$Out\tools" | Out-Null
$Out = (Resolve-Path $Out).Path
$free = (Get-PSDrive -Name ($Out.Substring(0, 1))).Free / 1GB
if ($free -lt 25) { Write-Warning ("묶음을 만들 드라이브의 여유 공간이 {0:N0}GB입니다. 약 20GB가 필요합니다." -f $free) }
Write-Host "묶음: $Out (커밋 $short)"

if (-not $QdrantVersion) {
    $m = Select-String -Path (Join-Path $root "docker-compose.yml") -Pattern 'qdrant/qdrant:(v[\d.]+)'
    $QdrantVersion = if ($m) { $m.Matches[0].Groups[1].Value } else { "v1.19.0" }
}

if (-not $EnvFile) {
    # 기본은 이 스크립트 옆의 서버용 설정(env.server, 모델 qwen3.5:9b 통일). 없으면 .env.example
    $srv = Join-Path $PSScriptRoot "env.server"
    $EnvFile = if (Test-Path $srv) { $srv } else { Join-Path $root ".env.example" }
}
if (-not (Test-Path $EnvFile)) { throw ".env 파일이 없습니다: $EnvFile" }
$envMap = Read-EnvFile $EnvFile
if (-not $Models -or $Models.Count -eq 0) {
    # app/config.py 기본값. VLM_MODEL(현장 사진)은 .env에 적었을 때만 담는다 — 없으면 경고만 붙고 텍스트로 검색한다.
    $defaults = [ordered]@{ EMBED_MODEL = "bge-m3"; LLM_MODEL = "qwen2.5:14b"; BRIEFING_VLM_MODEL = "qwen3.5:9b"; BRIEFING_LLM_MODEL = "qwen3.5:9b" }
    $list = foreach ($k in $defaults.Keys) { if ($envMap[$k]) { $envMap[$k] } else { $defaults[$k] } }
    if ($EnvFile -notlike "*.env.example" -and $envMap["VLM_MODEL"]) { $list += $envMap["VLM_MODEL"] }
    $Models = $list
}
$Models = @($Models | ForEach-Object { $_ -split "," } | ForEach-Object { $_.Trim() } | Where-Object { $_ } | Select-Object -Unique)
Write-Host "모델: $($Models -join ', ')"

# ── 1. 소스 ──
Step "소스 ($short)"
Remove-Item "$Out\src.zip" -ErrorAction SilentlyContinue
git archive --format=zip -o "$Out\src.zip" $sha
if ($LASTEXITCODE) { throw "git archive 실패" }
# 외부 API 키는 내부망에서 쓸 일이 없고 묶음이 돌아다니므로 비워서 담는다
$secretKeys = "GEMINI_API_KEY", "OPENAI_API_KEY", "TYPECAST_API_KEY", "DATA_GO_KR_KEY"
$envLines = Get-Content $EnvFile -Encoding UTF8 | ForEach-Object {
    if ($_ -match '^\s*([A-Z_]+)\s*=\s*\S' -and $secretKeys -contains $Matches[1]) { Write-Warning "$($Matches[1]) 값을 비워서 담습니다."; "$($Matches[1])=" } else { $_ }
}
[IO.File]::WriteAllLines("$Out\env.bundle", [string[]]$envLines, (New-Object Text.UTF8Encoding $false))
# 설치 스크립트는 묶는 소스와 같은 커밋의 것을 담는다
Copy-Item (Join-Path $root "scripts\offline\install.ps1") "$Out\install.ps1" -Force
$guide = Join-Path $root "scripts\offline\INSTALL.md"
if (Test-Path $guide) { Copy-Item $guide "$Out\설치방법.md" -Force }
else { Copy-Item (Join-Path $root "scripts\offline\README.txt") "$Out\설치방법.txt" -Force }   # INSTALL.md가 없던 옛 커밋

# ── 2. 파이썬 + wheel ──
Step "파이썬 $PythonVersion · 패키지 wheel"
$nupkg = "$Out\installers\python-$PythonVersion.nupkg"
Get-File "https://www.nuget.org/api/v2/package/python/$PythonVersion" $nupkg
# 서버와 똑같은 파이썬으로 wheel을 만들어야 버전·플랫폼이 맞는다 → 받은 nuget 파이썬을 임시로 풀어 쓴다.
$work = Join-Path $env:TEMP "ktx-pack-$short"
Remove-Item $work -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory $work | Out-Null
Expand-Nupkg $nupkg "$work\python"
$py = "$work\python\python.exe"
if ((Invoke-Quiet { & $py -m pip --version }).code) {
    & $py -m ensurepip
    if ($LASTEXITCODE) { throw "pip을 준비하지 못했습니다." }
}
Expand-Archive "$Out\src.zip" "$work\src"
& $py -m pip wheel --wheel-dir "$Out\wheels" "$work\src[$Extras]"
if ($LASTEXITCODE) { throw "pip wheel 실패" }
Get-ChildItem "$Out\wheels\ktx_maint_bot-*.whl" | Remove-Item          # 프로젝트는 서버에서 소스로 설치(-e)
& $py -m pip download --dest "$Out\wheels" --no-deps pip "setuptools>=68" wheel   # 서버에서 venv·편집 설치용
if ($LASTEXITCODE) { throw "pip download 실패" }

# ── 3. Qdrant ──
Step "Qdrant $QdrantVersion"
$qzip = "$Out\installers\qdrant-$QdrantVersion-windows.zip"
Get-File "https://github.com/qdrant/qdrant/releases/download/$QdrantVersion/qdrant-x86_64-pc-windows-msvc.zip" $qzip
Remove-Item "$Out\tools\qdrant" -Recurse -Force -ErrorAction SilentlyContinue
Expand-Archive $qzip "$Out\tools\qdrant"
if (-not (Test-Path "$Out\tools\qdrant\qdrant.exe")) { throw "qdrant.exe가 압축 안에 없습니다: $qzip" }

# ── 4. Ollama 설치 파일 + 모델 ──
Step "Ollama"
$ollamaVer = ""
$ollamaExe = Find-Ollama
if ($ollamaExe) {
    $v = (Invoke-Quiet { & $ollamaExe -v }).text
    if ($v -match '(\d+\.\d+\.\d+)') { $ollamaVer = $Matches[1] }
}
if ($ollamaVer) {
    # 이 PC와 같은 버전을 담는다 (모델을 받은 버전과 서버 버전이 같아야 안전)
    Get-File "https://github.com/ollama/ollama/releases/download/v$ollamaVer/OllamaSetup.exe" "$Out\installers\OllamaSetup.exe"
} else {
    Write-Host "  이 PC에 Ollama가 없어 최신 설치 파일을 담습니다."
    Get-File "https://github.com/ollama/ollama/releases/latest/download/OllamaSetup.exe" "$Out\installers\OllamaSetup.exe"
}
if (-not $NoPull) {
    # 모델을 받으려면 이 PC에도 Ollama가 있어야 한다 → 없으면 방금 담은 설치 파일로 조용히 설치하고 이어서 진행
    if (-not $ollamaExe) {
        Write-Host "  이 PC에 Ollama 설치 (모델을 받는 데 필요)"
        $p = Start-Process "$Out\installers\OllamaSetup.exe" -ArgumentList "/VERYSILENT", "/NORESTART", "/SUPPRESSMSGBOXES", "/SP-" -PassThru
        # -Wait는 설치 프로그램이 띄운 Ollama 앱(계속 떠 있음)까지 기다려 멈춘다 → 설치 프로그램 자체만 기다린다
        $null = $p.Handle; $p.WaitForExit()
        if ($p.ExitCode) { throw "Ollama 설치 실패 (종료 코드 $($p.ExitCode)). $Out\installers\OllamaSetup.exe를 직접 실행한 뒤 다시 실행하세요." }
        # 설치 프로그램이 띄운 Ollama 앱(환영 창·트레이)은 닫는다. 서버는 아래에서 창 없이 'ollama serve'로 띄움
        $odir = Join-Path $env:LOCALAPPDATA "Programs\Ollama"
        Start-Sleep 2
        Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($odir, [StringComparison]::OrdinalIgnoreCase) -and (Split-Path -Leaf $_.Path) -ne "ollama.exe" } | Stop-Process -Force -ErrorAction SilentlyContinue
        $ollamaExe = Find-Ollama
        if (-not $ollamaExe) { throw "Ollama를 설치했지만 실행 파일을 찾지 못했습니다. 새 PowerShell 창에서 다시 실행하세요." }
        $v = (Invoke-Quiet { & $ollamaExe -v }).text
        if ($v -match '(\d+\.\d+\.\d+)') { $ollamaVer = $Matches[1] }
    }
    if (-not (Test-Ollama)) {
        Write-Host "  Ollama 서버 시작"
        Start-Process $ollamaExe -ArgumentList "serve" -WindowStyle Hidden
        for ($i = 0; $i -lt 60 -and -not (Test-Ollama); $i++) { Start-Sleep 1 }
        if (-not (Test-Ollama)) { throw "Ollama 서버가 60초 안에 뜨지 않았습니다. Ollama를 직접 실행한 뒤 다시 실행하세요." }
    }
}

if (-not $OllamaModels) { $OllamaModels = if ($env:OLLAMA_MODELS) { $env:OLLAMA_MODELS } else { Join-Path $env:USERPROFILE ".ollama\models" } }
foreach ($m in $Models) {
    if (-not $NoPull) {
        & $ollamaExe pull $m
        if ($LASTEXITCODE) { throw "ollama pull 실패: $m" }
    }
    $manifest = Get-ManifestPath $OllamaModels $m
    if (-not (Test-Path $manifest)) {
        throw "모델 파일이 없습니다: $manifest`n  Ollama를 WSL에서 돌린다면 -OllamaModels로 WSL 쪽 모델 폴더(예: \\wsl.localhost\Ubuntu\usr\share\ollama\.ollama\models)를 지정하세요."
    }
    $json = Get-Content $manifest -Raw | ConvertFrom-Json
    $digests = @($json.config.digest) + @($json.layers | ForEach-Object { $_.digest })
    $rel = $manifest.Substring($OllamaModels.TrimEnd("\").Length + 1)
    New-Item -ItemType Directory -Force (Split-Path "$Out\ollama-models\$rel") | Out-Null
    Copy-Item $manifest "$Out\ollama-models\$rel" -Force
    $files = $digests | ForEach-Object { $_.Replace(":", "-") }
    New-Item -ItemType Directory -Force "$Out\ollama-models\blobs" | Out-Null
    robocopy "$OllamaModels\blobs" "$Out\ollama-models\blobs" @files /NFL /NDL /NJH /NJS /NP /R:2 /W:2 | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "모델 복사 실패: $m" }
    $global:LASTEXITCODE = 0
    foreach ($f in $files) { if (-not (Test-Path "$Out\ollama-models\blobs\$f")) { throw "모델 조각이 없습니다: $m ($f)" } }
    $gb = ($files | ForEach-Object { (Get-Item "$Out\ollama-models\blobs\$_").Length } | Measure-Object -Sum).Sum / 1GB
    Write-Host ("  {0}: {1:N1} GB" -f $m, $gb)
}

# ── 5. (선택) 음성 전용 환경 ──
$ttsPy = ""
if ($WithTts) {
    Step "MeloTTS 음성 환경"
    $venvTts = Join-Path $root ".venv-tts"
    $cfg = Join-Path $venvTts "pyvenv.cfg"
    if (-not (Test-Path $cfg)) {
        if ($clone) { throw "-WithTts는 저장소 안의 pack.ps1로만 됩니다 (저장소에서 scripts\setup_tts.ps1로 .venv-tts를 먼저 만듦)." }
        throw ".venv-tts가 없습니다. 먼저 scripts\setup_tts.ps1을 실행하세요."
    }
    $line = Select-String -Path $cfg -Pattern '^\s*version(_info)?\s*=\s*(\d+\.\d+\.\d+)' | Select-Object -First 1
    if (-not $line) { throw "pyvenv.cfg에서 파이썬 버전을 찾지 못했습니다: $cfg" }
    $ttsPy = $line.Matches[0].Groups[2].Value
    New-Item -ItemType Directory -Force "$Out\tts" | Out-Null
    Get-File "https://www.nuget.org/api/v2/package/python/$ttsPy" "$Out\installers\python-$ttsPy.nupkg"
    # venv는 기반 파이썬 경로(pyvenv.cfg의 home)만 바꾸면 옮겨진다. 서버에서 install.ps1이 고쳐 쓴다.
    Copy-Tree $venvTts "$Out\tts\venv" @("/MIR", "/XD", "__pycache__")
    $hub = if ($env:HF_HOME) { Join-Path $env:HF_HOME "hub" } else { Join-Path $env:USERPROFILE ".cache\huggingface\hub" }
    $need = "models--myshell-ai--MeloTTS-Korean", "models--kykim--bert-kor-base", "models--bert-base-uncased",
            "models--bert-base-multilingual-uncased", "models--tohoku-nlp--bert-base-japanese-v3"
    foreach ($d in $need) {
        if (-not (Test-Path "$hub\$d")) { throw "Hugging Face 모델이 없습니다: $hub\$d (setup_tts.ps1의 합성 확인까지 끝났는지 확인)" }
        Copy-Tree "$hub\$d" "$Out\tts\hf-hub\$d"
    }
    if (Test-Path "$env:APPDATA\nltk_data") { Copy-Tree "$env:APPDATA\nltk_data" "$Out\tts\nltk_data" }
}

# ── 6. (선택) 코레일 자료 ──
if ($KorailData) {
    Step "코레일 자료"
    if (-not (Test-Path $KorailData)) { throw "폴더가 없습니다: $KorailData" }
    Write-Warning "코레일 자료에는 개인 연락처가 있습니다. 묶음을 외부 저장소·메일로 보내지 마세요."
    Copy-Tree $KorailData "$Out\korail" @("/MIR")
}

# ── 7. 묶음 정보 ──
$info = [ordered]@{
    commit = $sha; created = (Get-Date).ToString("s"); python = $PythonVersion; extras = $Extras
    qdrant = $QdrantVersion; ollama = $ollamaVer; models = $Models; tts_python = $ttsPy; korail = [bool]$KorailData
}
$info | ConvertTo-Json | Set-Content "$Out\bundle.json" -Encoding UTF8
Remove-Item $work -Recurse -Force -ErrorAction SilentlyContinue
if ($clone) { Set-Location $startDir; Remove-Item $clone -Recurse -Force -ErrorAction SilentlyContinue }

$size = (Get-ChildItem $Out -Recurse -File | Measure-Object Length -Sum).Sum / 1GB
Write-Host ("`n완료: {0} ({1:N1} GB)" -f $Out, $size) -ForegroundColor Green
Write-Host "이 폴더를 통째로 서버에 옮긴 뒤, 서버에서:"
Write-Host "  powershell -ExecutionPolicy Bypass -File <묶음 폴더>\install.ps1"
