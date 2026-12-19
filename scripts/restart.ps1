# 코레일챗 서버를 다시 시작한다 (설정 .env를 고쳤거나 프로그램 파일을 바꾼 뒤).
#   powershell -ExecutionPolicy Bypass -File C:\ktx\scripts\restart.ps1
# Stop-ScheduledTask는 작업이 처음 띄운 powershell만 끄고 그 안의 서버(uvicorn)는 남겨 둬서, 옛 서버가 포트를 계속 잡는다.
# 그래서 포트를 쓰는 프로세스와 음성 작업 프로세스까지 끈 뒤 작업을 다시 시작한다.
param([string]$TaskName = "KTX-Server", [int]$Port = 8000, [int]$TimeoutSec = 120)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot

if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) { Stop-ScheduledTask -TaskName $TaskName }
Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
    ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -like "*melo_worker*" -and $_.CommandLine -like "*$root*" } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
$deadline = (Get-Date).AddSeconds(30)
while (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
    if ((Get-Date) -gt $deadline) { throw "포트 $Port 을(를) 쓰는 프로세스가 꺼지지 않습니다." }
    Start-Sleep 1
}
Write-Host "서버를 껐습니다. 다시 시작합니다."

if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Start-ScheduledTask -TaskName $TaskName
} else {
    Write-Warning "작업 스케줄러에 $TaskName 이(가) 없습니다. 이 창에서 직접 띄웁니다(창을 닫으면 서버도 꺼짐)."
    & (Join-Path $PSScriptRoot "start.ps1")
    return
}
$deadline = (Get-Date).AddSeconds($TimeoutSec)
while ((Get-Date) -lt $deadline) {
    try {
        $h = Invoke-RestMethod "http://127.0.0.1:$Port/health" -TimeoutSec 5
        Write-Host ("다시 시작 완료: qdrant {0}, ollama {1}" -f $h.qdrant, $h.ollama) -ForegroundColor Green
        return
    } catch { Start-Sleep 3 }
}
throw "서버가 ${TimeoutSec}초 안에 뜨지 않았습니다. 로그: $root\Data\using\server.log"
