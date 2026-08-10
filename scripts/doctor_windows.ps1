[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectDir = Split-Path -Parent $ScriptDir
$PythonBin = Join-Path $ProjectDir ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $PythonBin)) {
    throw "尚未安装环境，请先运行 scripts\setup_windows.cmd。"
}

$PreviousOffline = $env:MAJSOULMAX_OFFLINE
$DoctorExit = 1
try {
    $env:MAJSOULMAX_OFFLINE = "1"
    & $PythonBin (Join-Path $ScriptDir "doctor.py")
    $DoctorExit = $LASTEXITCODE
}
finally {
    if ($null -eq $PreviousOffline) {
        Remove-Item Env:MAJSOULMAX_OFFLINE -ErrorAction SilentlyContinue
    }
    else {
        $env:MAJSOULMAX_OFFLINE = $PreviousOffline
    }
}
exit $DoctorExit
