[CmdletBinding()]
param(
    [switch]$Offline
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectDir = Split-Path -Parent $ScriptDir
$PythonBin = Join-Path $ProjectDir ".venv\Scripts\python.exe"
$RuntimeDir = Join-Path $ProjectDir ".runtime"
$LogDir = Join-Path $ProjectDir "logs"
$StateFile = Join-Path $RuntimeDir "proxy.windows.json"
$ProxyLog = Join-Path $LogDir "proxy.log"
$ProxyErrorLog = Join-Path $LogDir "proxy-error.log"
$ChromeProfile = Join-Path $RuntimeDir "chrome-profile-windows"
$ProxyHost = if ($env:MAJSOULMAX_HOST) { $env:MAJSOULMAX_HOST } else { "127.0.0.1" }
$ProxyPort = if ($env:MAJSOULMAX_PORT) { [int]$env:MAJSOULMAX_PORT } else { 23410 }
$StartupTimeoutSeconds = if ($env:MAJSOULMAX_STARTUP_TIMEOUT) { [int]$env:MAJSOULMAX_STARTUP_TIMEOUT } else { 2100 }
$GameUrl = if ($env:MAJSOULMAX_GAME_URL) { $env:MAJSOULMAX_GAME_URL } else { "https://game.maj-soul.com/1/" }
$StartedProxy = $false
$ProxyProcess = $null

if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) {
    throw "此启动器仅用于 Windows。"
}
if ($StartupTimeoutSeconds -le 0) {
    throw "MAJSOULMAX_STARTUP_TIMEOUT 必须是大于 0 的整数秒数。"
}

function Find-Chrome {
    if ($env:MAJSOULMAX_CHROME_BIN -and (Test-Path -LiteralPath $env:MAJSOULMAX_CHROME_BIN)) {
        return (Resolve-Path -LiteralPath $env:MAJSOULMAX_CHROME_BIN).Path
    }
    $Candidates = @()
    foreach ($Root in @(${env:ProgramFiles}, ${env:ProgramFiles(x86)}, ${env:LOCALAPPDATA})) {
        if ($Root) {
            $Candidates += Join-Path $Root "Google\Chrome\Application\chrome.exe"
        }
    }
    foreach ($Candidate in $Candidates) {
        if ($Candidate -and (Test-Path -LiteralPath $Candidate)) {
            return $Candidate
        }
    }
    return $null
}

function Get-RecordedProxy {
    if (-not (Test-Path -LiteralPath $StateFile)) {
        return $null
    }
    try {
        $State = Get-Content -LiteralPath $StateFile -Raw | ConvertFrom-Json
        $Process = Get-Process -Id ([int]$State.pid) -ErrorAction Stop
        $ExpectedTicks = ([DateTime]::Parse([string]$State.start_time_utc)).ToUniversalTime().Ticks
        if ($Process.StartTime.ToUniversalTime().Ticks -ne $ExpectedTicks) {
            throw "PID 已被其他进程复用"
        }
        return $Process
    }
    catch {
        Remove-Item -LiteralPath $StateFile -Force -ErrorAction SilentlyContinue
        return $null
    }
}

function Test-TcpPort {
    param([string]$HostName, [int]$Port)
    $Client = [System.Net.Sockets.TcpClient]::new()
    try {
        $Result = $Client.BeginConnect($HostName, $Port, $null, $null)
        if (-not $Result.AsyncWaitHandle.WaitOne(250)) {
            return $false
        }
        $Client.EndConnect($Result)
        return $Client.Connected
    }
    catch {
        return $false
    }
    finally {
        $Client.Dispose()
    }
}

if (-not (Test-Path -LiteralPath $PythonBin)) {
    & (Join-Path $ScriptDir "setup_windows.ps1")
}
if (-not (Test-Path -LiteralPath $PythonBin)) {
    throw "未找到虚拟环境 Python：$PythonBin"
}

$ChromeBin = Find-Chrome
if (-not $ChromeBin) {
    throw "未找到 Google Chrome。安装 Chrome，或用 MAJSOULMAX_CHROME_BIN 指定 chrome.exe。"
}

New-Item -ItemType Directory -Force -Path $RuntimeDir, $LogDir, $ChromeProfile | Out-Null
$ProxyProcess = Get-RecordedProxy

try {
    if (-not $ProxyProcess) {
        $PreviousHost = $env:MAJSOULMAX_HOST
        $PreviousPort = $env:MAJSOULMAX_PORT
        $PreviousOffline = $env:MAJSOULMAX_OFFLINE
        try {
            $env:MAJSOULMAX_HOST = $ProxyHost
            $env:MAJSOULMAX_PORT = [string]$ProxyPort
            if ($Offline -or $env:MAJSOULMAX_OFFLINE -eq "1") {
                $env:MAJSOULMAX_OFFLINE = "1"
            }
            else {
                $env:MAJSOULMAX_OFFLINE = "0"
            }
            $AddonsPath = Join-Path $ProjectDir "addons.py"
            $ProxyProcess = Start-Process -FilePath $PythonBin `
                -ArgumentList @("`"$AddonsPath`"") `
                -WorkingDirectory $ProjectDir `
                -WindowStyle Hidden `
                -RedirectStandardOutput $ProxyLog `
                -RedirectStandardError $ProxyErrorLog `
                -PassThru
            $StartedProxy = $true
            [ordered]@{
                pid = $ProxyProcess.Id
                start_time_utc = $ProxyProcess.StartTime.ToUniversalTime().ToString("o")
            } | ConvertTo-Json | Set-Content -LiteralPath $StateFile -Encoding UTF8
        }
        finally {
            if ($null -eq $PreviousHost) { Remove-Item Env:MAJSOULMAX_HOST -ErrorAction SilentlyContinue } else { $env:MAJSOULMAX_HOST = $PreviousHost }
            if ($null -eq $PreviousPort) { Remove-Item Env:MAJSOULMAX_PORT -ErrorAction SilentlyContinue } else { $env:MAJSOULMAX_PORT = $PreviousPort }
            if ($null -eq $PreviousOffline) { Remove-Item Env:MAJSOULMAX_OFFLINE -ErrorAction SilentlyContinue } else { $env:MAJSOULMAX_OFFLINE = $PreviousOffline }
        }
    }

    $Ready = $false
    $StartupDeadline = [DateTime]::UtcNow.AddSeconds($StartupTimeoutSeconds)
    while ([DateTime]::UtcNow -lt $StartupDeadline) {
        $ProxyProcess.Refresh()
        if ($ProxyProcess.HasExited) {
            $Tail = if (Test-Path -LiteralPath $ProxyErrorLog) { (Get-Content -LiteralPath $ProxyErrorLog -Tail 60) -join [Environment]::NewLine } else { "" }
            throw "代理启动失败。错误日志：`n$Tail"
        }
        if (Test-TcpPort -HostName $ProxyHost -Port $ProxyPort) {
            $Ready = $true
            break
        }
        Start-Sleep -Seconds 1
    }
    if (-not $Ready) {
        throw "代理在 $StartupTimeoutSeconds 秒内未就绪，请检查 $ProxyLog 和 $ProxyErrorLog"
    }

    $CaCertificate = Join-Path $env:USERPROFILE ".mitmproxy\mitmproxy-ca-cert.pem"
    if (-not (Test-Path -LiteralPath $CaCertificate)) {
        throw "未找到 mitmproxy CA 证书：$CaCertificate"
    }
    $SpkiHash = ((& $PythonBin (Join-Path $ScriptDir "cert_spki.py") $CaCertificate) | Select-Object -Last 1).Trim()
    if ($LASTEXITCODE -ne 0 -or $SpkiHash -notmatch '^[A-Za-z0-9+/]{43}=$') {
        throw "无法计算 mitmproxy CA 的 Chrome SPKI 白名单。"
    }

    $PacUrl = "http://${ProxyHost}:${ProxyPort}/majsoulmax.pac"
    $ChromeArguments = @(
        "--user-data-dir=`"$ChromeProfile`"",
        "--proxy-pac-url=$PacUrl",
        "--ignore-certificate-errors-spki-list=$SpkiHash",
        "--disable-quic",
        "--no-first-run",
        "--no-default-browser-check",
        $GameUrl
    )
    Start-Process -FilePath $ChromeBin -ArgumentList $ChromeArguments | Out-Null

    Write-Host "已启动雀魂专用 Chrome；没有修改系统代理或 Windows 根证书。"
    Write-Host "代理日志：$ProxyLog"
    Write-Host "错误日志：$ProxyErrorLog"
    Write-Host "请保持此窗口运行；按 Ctrl+C 或运行 scripts\stop_windows.cmd 停止代理。"

    while (-not $ProxyProcess.HasExited) {
        Start-Sleep -Seconds 1
        $ProxyProcess.Refresh()
    }
}
finally {
    if ($StartedProxy) {
        & (Join-Path $ScriptDir "stop_windows.ps1")
    }
}
