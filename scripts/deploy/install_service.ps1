# 서버를 작업 스케줄러 'KTX-Server'로 등록한다 (배포 PC에서 한 번만, 배포 폴더 안의 이 파일로 실행).
#   powershell -ExecutionPolicy Bypass -File scripts\deploy\install_service.ps1
# 로그온할 때 자동으로 뜨고, 꺼지면 1분 뒤 다시 띄운다(3번까지). Ollama·Docker Desktop이 사용자 세션에서 돌기 때문에
# '로그온한 경우에만 실행'으로 둔다. 로그는 Data\using\server.log (시작할 때마다 새로 씀).
param([string]$TaskName = "KTX-Server")
$ErrorActionPreference = "Stop"
$root = Split-Path (Split-Path $PSScriptRoot)
New-Item -ItemType Directory -Force (Join-Path $root "Data\using") | Out-Null

# 창 없이 띄운다: 숨긴 powershell이 cmd를 부르고, cmd·start.ps1은 그 숨긴 콘솔을 물려받는다(로그온 때 잠깐 깜빡일 수 있음).
# 검은 창이 보이면 사람이 닫아 서버가 꺼지므로. 로그 리디렉션은 cmd가 맡는다(PowerShell 5.1의 *>는 UTF-16으로 써서).
$cmd = '-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -Command "& cmd.exe /c ''powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start.ps1 > Data\using\server.log 2>&1''; exit $LASTEXITCODE"'
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $cmd -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Description "KTX 현업 AX 에이전트 서버 ($root)" -Force | Out-Null
Write-Host "등록 완료: $TaskName ($root). 지금 띄우려면 Start-ScheduledTask -TaskName $TaskName"
