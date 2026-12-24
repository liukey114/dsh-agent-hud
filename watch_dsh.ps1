#requires -Version 5.1
<#
Agent HUD 独立旁路观察器（只读）
- 不加载进 DSH、不调用 DSH 端口/模型、不改 DSH 文件。
- 只读取 DSH 本地会话日志 + 未压缩的投影缓存，经 dsh_snapshot.mjs 生成一句状态，原子写入
  %APPDATA%\AgentHUD\progress.json，由独立的 HUD 窗口读取。
用法：
  pwsh -NoProfile -WindowStyle Hidden -File D:\DSH\AgentHUD\watch_dsh.ps1
  pwsh -NoProfile -File D:\DSH\AgentHUD\watch_dsh.ps1 -Once -SessionId <会话ID>
#>
param(
    [string]$SessionId = "",
    [int]$IntervalMs = 1200,
    [switch]$Once
)
$ErrorActionPreference = "Stop"
$root = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Path }
$helper = Join-Path $root "dsh_snapshot.mjs"
$appDir = Join-Path $env:APPDATA "AgentHUD"
$progressPath = Join-Path $appDir "progress.json"
$tmpPath = Join-Path $appDir "progress.watch.tmp"
$pidPath = Join-Path $appDir "watch.pid"
$logPath = Join-Path $appDir "watch.log"
$sessionsRoot = Join-Path $env:USERPROFILE ".dsh\sessions"
$node = Join-Path $env:USERPROFILE ".dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin\node.exe"
if (-not (Test-Path -LiteralPath $node)) { $node = "node" }
New-Item -ItemType Directory -Force -Path $appDir | Out-Null
$enc = New-Object System.Text.UTF8Encoding($false)
try { [Console]::OutputEncoding = $enc } catch { }
$OutputEncoding = $enc

function Find-Session {
    if (-not (Test-Path -LiteralPath $sessionsRoot)) { return $null }
    $pattern = if ($SessionId) { "$SessionId.v4.jsonl.zstd" } else { "session.v4.jsonl.zstd" }
    $candidates = Get-ChildItem -LiteralPath $sessionsRoot -Recurse -File -Filter $pattern -ErrorAction SilentlyContinue
    if (-not $SessionId) {
        # Each DSH child agent also writes <childId>/session.v4.jsonl.zstd and is
        # often the newest file. Only follow top-level main sessions; children are
        # read by dsh_snapshot.mjs itself as rows under the parent.
        $candidates = $candidates | Where-Object { $_.Directory.Name -like 'session-*' }
    }
    $f = $candidates | Sort-Object LastWriteTimeUtc -Descending | Select-Object -First 1
    return $f
}

function Write-Snapshot([string]$file) {
    if (-not $file) { return $false }
    try {
        $raw = & $node $helper $file 2>$null
        if ($LASTEXITCODE -ne 0 -or -not $raw) { return $false }
        $json = ($raw | Out-String).Trim()
        $null = $json | ConvertFrom-Json
        [System.IO.File]::WriteAllText($tmpPath, $json, $enc)
        Move-Item -LiteralPath $tmpPath -Destination $progressPath -Force
        return $true
    } catch {
        try {
            $stamp = (Get-Date).ToString("HH:mm:ss")
            $msg = $_.Exception.Message
            if ($msg.Length -gt 240) { $msg = $msg.Substring(0, 240) }
            [System.IO.File]::WriteAllText($logPath, "[$stamp] $msg`n", $enc)
        } catch { }
        return $false
    }
}

$mutex = $null
if (-not $Once) {
    $createdNew = $false
    $mutex = New-Object System.Threading.Mutex($true, "Local\AgentHUDWatch-v1", [ref]$createdNew)
    if (-not $createdNew) {
        try { if (-not $mutex.WaitOne(0)) { exit 0 } } catch { exit 0 }
    }
}
try {
    [System.IO.File]::WriteAllText($pidPath, [string]$PID, $enc)
    $cached = $null
    $cachedAt = [datetime]::MinValue
    if ($Once) {
        $cached = Find-Session
        if (-not (Write-Snapshot $cached.FullName)) { exit 1 }
        Write-Output "snapshot written: $($cached.FullName)"
        exit 0
    }
    while ($true) {
        $now = [datetime]::UtcNow
        if ($null -eq $cached -or (($now - $cachedAt).TotalSeconds -gt 12)) {
            $cached = Find-Session
            $cachedAt = $now
        }
        if ($cached) { [void](Write-Snapshot $cached.FullName) }
        Start-Sleep -Milliseconds ([Math]::Max(300, $IntervalMs))
    }
} finally {
    try {
        if ((Test-Path -LiteralPath $pidPath) -and ((Get-Content -Raw -LiteralPath $pidPath -ErrorAction SilentlyContinue).Trim() -eq [string]$PID)) {
            Remove-Item -LiteralPath $pidPath -Force -ErrorAction SilentlyContinue
        }
    } catch { }
    if ($mutex) { try { $mutex.ReleaseMutex() } catch { }; $mutex.Dispose() }
}
