<#
.SYNOPSIS
  Sets up Qdrant on the Bizfly cloud server and uploads the local points to it.
.DESCRIPTION
  Qdrant listens on the server's loopback only; the points go through a temporary SSH tunnel.
  By default only missing points are uploaded (see scripts/push_qdrant_bizfly.py). Images go
  to Simple Storage separately: scripts/push_images_s3.py.
.EXAMPLE
  .\scripts\deploy_bizfly.ps1                # server config + missing points
  .\scripts\deploy_bizfly.ps1 -SkipQdrant    # server config only
#>
param(
    # Default: the host of QDRANT_SSH_TUNNEL in .env (the address stays out of the repository).
    [string]$ServerIp = "",
    [string]$SshUser = "root",
    [string]$SshKey = "$HOME\.ssh\bizfly_vlookup",
    [switch]$SkipQdrant,
    [switch]$OverwriteQdrant,
    [switch]$RecreateQdrant
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\product-ingest\Scripts\python.exe"
$SshOpts = @("-i", $SshKey, "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=15")
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)

if (-not $ServerIp) {
    foreach ($line in Get-Content (Join-Path $Root ".env") -Encoding UTF8) {
        if ($line -match '^\s*QDRANT_SSH_TUNNEL\s*=\s*"?([^@\s"]+)@([^\s"]+)') {
            if (-not $PSBoundParameters.ContainsKey("SshUser")) { $SshUser = $Matches[1] }
            $ServerIp = $Matches[2]
        }
    }
}
if (-not $ServerIp) { throw "Pass -ServerIp, or set QDRANT_SSH_TUNNEL=user@host in .env." }

# Some Bizfly Ubuntu images refuse root and name the user to log in as.
$prevPref = $ErrorActionPreference
$ErrorActionPreference = "Continue"
$probe = & ssh @SshOpts "$SshUser@$ServerIp" "whoami" 2>&1 | Out-String
$ErrorActionPreference = $prevPref
if ($probe -match 'login as the user "([^"]+)"') {
    $SshUser = $Matches[1]
    Write-Host "    -> using the image's default user: $SshUser" -ForegroundColor Yellow
}
$target = "$SshUser@$ServerIp"

Write-Host "==> [1/3] Uploading the server config to $target ..." -ForegroundColor Cyan
& ssh @SshOpts $target "sudo mkdir -p /opt/vlookup-db && sudo chown -R ${SshUser}:${SshUser} /opt/vlookup-db"
if ($LASTEXITCODE -ne 0) { throw "SSH to $target failed" }

foreach ($file in @("compose.yaml", "setup-server.sh", "harden-ssh.sh")) {
    # LF line endings, or bash on the server fails on '\r'.
    $content = (Get-Content -Raw -Encoding UTF8 (Join-Path $Root "infra\bizfly\$file")) -replace "`r`n", "`n"
    $tmpFile = Join-Path $env:TEMP "bizfly_$file"
    [System.IO.File]::WriteAllText($tmpFile, $content, $Utf8NoBom)
    & scp @SshOpts $tmpFile "${target}:/opt/vlookup-db/$file"
    if ($LASTEXITCODE -ne 0) { throw "Uploading $file failed" }
    Remove-Item $tmpFile -Force
}

Write-Host "==> [2/3] Swap, Docker, key-only SSH and Qdrant on the server ..." -ForegroundColor Cyan
$prevPref = $ErrorActionPreference
$ErrorActionPreference = "Continue"
$setupLines = & ssh @SshOpts $target "sudo bash /opt/vlookup-db/setup-server.sh" 2>&1
$setupCode = $LASTEXITCODE
$ErrorActionPreference = $prevPref
$qdrantKey = ""
foreach ($line in $setupLines) {
    $s = [string]$line
    if ($s -match '^QDRANT_API_KEY=(.+)$') { $qdrantKey = $Matches[1].Trim() } else { Write-Host "    $s" }
}
if ($setupCode -ne 0) { throw "setup-server.sh failed (exit $setupCode)" }
if (-not $qdrantKey) { throw "Could not read QDRANT_API_KEY from the server." }

if (-not $SkipQdrant) {
    Write-Host "==> [3/3] Uploading points through a temporary SSH tunnel ..." -ForegroundColor Cyan
    $port = 16335
    $tunnelArgs = @("-i", "`"$SshKey`"", "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes",
        "-N", "-L", "127.0.0.1:${port}:127.0.0.1:6333", $target)
    $tunnelProc = Start-Process -FilePath "ssh" -ArgumentList $tunnelArgs -PassThru -WindowStyle Hidden
    $prevKey = $env:QDRANT_API_KEY
    try {
        $deadline = (Get-Date).AddSeconds(30)
        while (-not (Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue)) {
            if ($tunnelProc.HasExited -or (Get-Date) -gt $deadline) { throw "The SSH tunnel did not open." }
            Start-Sleep -Milliseconds 500
        }
        # The key goes through the environment, not the command line.
        $env:QDRANT_API_KEY = $qdrantKey
        $pushArgs = @((Join-Path $Root "scripts\push_qdrant_bizfly.py"), "--url", "http://127.0.0.1:$port")
        if ($OverwriteQdrant) { $pushArgs += "--overwrite" }
        if ($RecreateQdrant) { $pushArgs += "--recreate" }
        & $Python @pushArgs
        if ($LASTEXITCODE -ne 0) { throw "Uploading to Qdrant failed" }
    } finally {
        $env:QDRANT_API_KEY = $prevKey
        if ($tunnelProc -and -not $tunnelProc.HasExited) {
            Stop-Process -Id $tunnelProc.Id -Force -ErrorAction SilentlyContinue
        }
    }
}

Write-Host "`nDone. The app reaches this Qdrant with these lines in .env:" -ForegroundColor Green
Write-Host "QDRANT_URL=http://127.0.0.1:16333"
Write-Host "QDRANT_SSH_TUNNEL=$target"
Write-Host "QDRANT_PREFER_GRPC=false"
Write-Host "QDRANT_API_KEY=<the value in /opt/vlookup-db/.env on the server>"
