[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectDir = Split-Path -Parent $ScriptDir
$VenvDir = Join-Path $ProjectDir ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"

if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) {
    throw "此安装器仅用于 Windows。"
}

function Test-PythonVersion {
    param(
        [Parameter(Mandatory = $true)][string]$Command,
        [string[]]$PrefixArguments = @()
    )
    try {
        & $Command @PrefixArguments -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)" 2>$null
        return $LASTEXITCODE -eq 0
    }
    catch {
        return $false
    }
}

$PythonCommand = $null
$PythonPrefixArguments = @()
if ($env:MAJSOULMAX_PYTHON -and (Test-Path -LiteralPath $env:MAJSOULMAX_PYTHON)) {
    if (Test-PythonVersion -Command $env:MAJSOULMAX_PYTHON) {
        $PythonCommand = $env:MAJSOULMAX_PYTHON
    }
}

if (-not $PythonCommand) {
    $Launcher = Get-Command "py.exe" -ErrorAction SilentlyContinue
    if ($Launcher -and (Test-PythonVersion -Command $Launcher.Source -PrefixArguments @("-3.12"))) {
        $PythonCommand = $Launcher.Source
        $PythonPrefixArguments = @("-3.12")
    }
}

if (-not $PythonCommand) {
    foreach ($Name in @("python.exe", "python3.exe")) {
        $Candidate = Get-Command $Name -ErrorAction SilentlyContinue
        if ($Candidate -and (Test-PythonVersion -Command $Candidate.Source)) {
            $PythonCommand = $Candidate.Source
            break
        }
    }
}

if (-not $PythonCommand) {
    throw "需要 Python 3.12 或更高版本。请从 https://www.python.org/downloads/windows/ 安装，并勾选 Add Python to PATH。"
}

$PythonVersion = (& $PythonCommand @PythonPrefixArguments --version 2>&1 | Select-Object -Last 1)
Write-Host "使用 $PythonVersion ($PythonCommand)"

if (-not (Test-Path -LiteralPath $VenvPython)) {
    & $PythonCommand @PythonPrefixArguments -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) {
        throw "创建虚拟环境失败。"
    }
}
elseif (-not (Test-PythonVersion -Command $VenvPython)) {
    Write-Host "正在将现有虚拟环境升级到 Python 3.12+……"
    & $PythonCommand @PythonPrefixArguments -m venv --upgrade $VenvDir
    if ($LASTEXITCODE -ne 0) {
        throw "升级虚拟环境失败，请备份配置后删除 .venv 并重试。"
    }
}

& $VenvPython -m pip install -r (Join-Path $ProjectDir "requirements.txt")
if ($LASTEXITCODE -ne 0) {
    throw "安装 Python 依赖失败。"
}

$PreviousOffline = $env:MAJSOULMAX_OFFLINE
try {
    $env:MAJSOULMAX_OFFLINE = "1"
    & $VenvPython (Join-Path $ScriptDir "doctor.py")
    if ($LASTEXITCODE -ne 0) {
        throw "环境自检失败。"
    }
}
finally {
    if ($null -eq $PreviousOffline) {
        Remove-Item Env:MAJSOULMAX_OFFLINE -ErrorAction SilentlyContinue
    }
    else {
        $env:MAJSOULMAX_OFFLINE = $PreviousOffline
    }
}

Write-Host "安装完成。运行 scripts\run_windows_web.cmd 即可启动。"
