<#
.SYNOPSIS
  Keeps an SSH tunnel to the cloud Qdrant open: 127.0.0.1:<port> here -> the server's loopback.
.DESCRIPTION
  The cloud Qdrant is not reachable from the internet (infra/bizfly/compose.yaml); this tunnel
  is the encrypted way in. Settings come from .env unless given as parameters:
    QDRANT_SSH_TUNNEL=root@<server ip>
    QDRANT_URL=http://127.0.0.1:16333      (its port is the local end of the tunnel)
    QDRANT_SSH_KEY=<path>                  (optional, default ~/.ssh/bizfly_vlookup)
  Reconnects when the connection drops. Ctrl+C or closing the window ends it.
.EXAMPLE
  .\scripts\qdrant_tunnel.ps1
#>
param(
    [string]$Server = "",
    [string]$SshKey = "",
    [int]$LocalPort = 0
)

$ErrorActionPreference = "Stop"
$envPath = Join-Path (Split-Path -Parent $PSScriptRoot) ".env"
$cfg = @{}
if (Test-Path $envPath) {
    foreach ($line in Get-Content $envPath -Encoding UTF8) {
        if ($line -match '^\s*(QDRANT_URL|QDRANT_SSH_TUNNEL|QDRANT_SSH_KEY)\s*=\s*(.+?)\s*$') {
            $cfg[$Matches[1]] = $Matches[2].Trim('"', "'")
        }
    }
}
if (-not $Server) { $Server = $cfg["QDRANT_SSH_TUNNEL"] }
if (-not $Server) { throw "Set QDRANT_SSH_TUNNEL=user@host in .env or pass -Server." }
if (-not $SshKey) { $SshKey = $cfg["QDRANT_SSH_KEY"] }
if (-not $SshKey) { $SshKey = Join-Path $HOME ".ssh\bizfly_vlookup" }
if (-not $LocalPort) {
    $LocalPort = if ($cfg["QDRANT_URL"] -match '^https?://(127\.0\.0\.1|localhost):(\d+)') { [int]$Matches[2] } else { 16333 }
}
if ($LocalPort -eq 6333) { throw "Port 6333 belongs to the local Qdrant container; use another port, e.g. 16333." }
if (Get-NetTCPConnection -State Listen -LocalPort $LocalPort -ErrorAction SilentlyContinue) {
    Write-Host "Port $LocalPort is already listening; the tunnel seems to be open."
    return
}

$GrpcLocalPort = $LocalPort + 1
while ($true) {
    Write-Host "$(Get-Date -Format HH:mm:ss) tunnel 127.0.0.1:$LocalPort (REST) + :$GrpcLocalPort (gRPC) -> ${Server} (Qdrant)"
    & ssh -N -i $SshKey -o BatchMode=yes -o ExitOnForwardFailure=yes -o ConnectTimeout=15 `
        -o TCPKeepAlive=yes -o IPQoS=lowdelay `
        -o ServerAliveInterval=15 -o ServerAliveCountMax=3 -o StrictHostKeyChecking=accept-new `
        -L "127.0.0.1:${LocalPort}:127.0.0.1:6333" `
        -L "127.0.0.1:${GrpcLocalPort}:127.0.0.1:6334" $Server
    Write-Host "$(Get-Date -Format HH:mm:ss) tunnel closed (ssh exit $LASTEXITCODE); reconnecting in 5 s"
    Start-Sleep -Seconds 5
}
