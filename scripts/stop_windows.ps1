[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectDir = Split-Path -Parent $ScriptDir
$StateFile = Join-Path $ProjectDir ".runtime\proxy.windows.json"

if (-not (Test-Path -LiteralPath $StateFile)) {
    Write-Host "代理未运行。"
    exit 0
}

try {
    $State = Get-Content -LiteralPath $StateFile -Raw | ConvertFrom-Json
    $Process = Get-Process -Id ([int]$State.pid) -ErrorAction Stop
    $ExpectedTicks = ([DateTime]::Parse([string]$State.start_time_utc)).ToUniversalTime().Ticks
    if ($Process.StartTime.ToUniversalTime().Ticks -ne $ExpectedTicks) {
        throw "PID 已被其他进程复用，拒绝停止该进程。"
    }
}
catch {
    Remove-Item -LiteralPath $StateFile -Force -ErrorAction SilentlyContinue
    Write-Warning "代理状态已失效；没有停止任何进程。$($_.Exception.Message)"
    exit 0
}

Stop-Process -Id $Process.Id
for ($Attempt = 0; $Attempt -lt 40; $Attempt++) {
    if (-not (Get-Process -Id $Process.Id -ErrorAction SilentlyContinue)) {
        break
    }
    Start-Sleep -Milliseconds 100
}
if (Get-Process -Id $Process.Id -ErrorAction SilentlyContinue) {
    Stop-Process -Id $Process.Id -Force
}
Remove-Item -LiteralPath $StateFile -Force -ErrorAction SilentlyContinue
Write-Host "雀魂 MAX 代理已停止。"
