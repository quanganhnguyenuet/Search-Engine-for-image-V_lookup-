<#
.SYNOPSIS
  Starts the demo on this machine: API on :8000, production web on 127.0.0.1:3000, and
  optionally a Cloudflare Tunnel to the web server.
.DESCRIPTION
  The API and the web server open in their own windows. The script stops before the tunnel
  if a safety check fails. See docs/huong-dan-khoi-dong.md.

  -Expose api: the web runs on Render (render.yaml), so only the API starts here and the
  tunnel points at it. Put the printed trycloudflare.com address in API_PROXY_URL on Render.
.EXAMPLE
  .\scripts\start_demo.ps1                       # local only
  .\scripts\start_demo.ps1 -Tunnel quick         # random trycloudflare.com address
  .\scripts\start_demo.ps1 -Tunnel named -TunnelName vlookup
  .\scripts\start_demo.ps1 -Expose api -Tunnel quick   # API for the web on Render
#>
param(
    [ValidateSet("none", "quick", "named")]
    [string]$Tunnel = "none",
    [string]$TunnelName = "vlookup",
    [ValidateSet("web", "api")]
    [string]$Expose = "web",
    [switch]$SkipBuild
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$web = Join-Path $root "apps\web"
$python = Join-Path $root ".venv\product-ingest\Scripts\python.exe"
$apiUrl = "http://127.0.0.1:8000"
$webUrl = "http://127.0.0.1:3000"

function Get-HttpStatus([string]$Url, [string]$Method = "GET") {
    $status = & curl.exe -s -o NUL -m 20 -w "%{http_code}" -X $Method $Url
    return [int]$status
}

function Wait-HttpOk([string]$Url, [int]$Seconds, [string]$Name) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        if ((Get-HttpStatus $Url) -eq 200) { return }
        Start-Sleep -Seconds 3
    }
    throw "$Name did not answer at $Url within $Seconds seconds. Look at its window."
}

function Assert-Status([string]$Url, [int]$Expected, [string]$What, [string]$Method = "GET") {
    $actual = Get-HttpStatus $Url $Method
    if ($actual -ne $Expected) { throw "$What (expected HTTP $Expected, got $actual from $Url)" }
    Write-Host "  ok  $What"
}

if (-not (Test-Path $python)) { throw "Python venv not found: $python" }

if ($Expose -eq "web") {
    $wanted = (Get-Content (Join-Path $web "package.json") -Raw | ConvertFrom-Json).dependencies.next
    $installedFile = Join-Path $web "node_modules\next\package.json"
    $installed = if (Test-Path $installedFile) { (Get-Content $installedFile -Raw | ConvertFrom-Json).version }
    if ($installed -ne $wanted) {
        throw "next $wanted is required but '$installed' is installed. Stop the web server, then: cd apps\web; npm ci"
    }

    if (Get-NetTCPConnection -State Listen -LocalPort 3000 -ErrorAction SilentlyContinue) {
        throw "Port 3000 is in use (npm run dev?). Stop it first: the tunnel must serve the production build."
    }
}

if ($Tunnel -ne "none" -and -not (Get-Command cloudflared -ErrorAction SilentlyContinue)) {
    throw "cloudflared is not installed. Install it, open a new terminal and run this again."
}

# --- Qdrant ------------------------------------------------------------------------------
# Follows .env: the cloud Qdrant through an SSH tunnel (QDRANT_SSH_TUNNEL), another remote
# cluster (QDRANT_URL), or by default the local Docker container.
$dotEnvPath = Join-Path $root ".env"
$cfgQdrantUrl = ""
$cfgQdrantKey = ""
$cfgSshTunnel = ""
if (Test-Path $dotEnvPath) {
    foreach ($line in Get-Content $dotEnvPath -Encoding UTF8) {
        if ($line -match '^\s*QDRANT_URL\s*=\s*(.+?)\s*$') { $cfgQdrantUrl = $Matches[1].Trim('"', "'") }
        if ($line -match '^\s*QDRANT_API_KEY\s*=\s*(.*?)\s*$') { $cfgQdrantKey = $Matches[1].Trim('"', "'") }
        if ($line -match '^\s*QDRANT_SSH_TUNNEL\s*=\s*(.+?)\s*$') { $cfgSshTunnel = $Matches[1].Trim('"', "'") }
    }
}
if (-not $cfgQdrantUrl) { $cfgQdrantUrl = "http://127.0.0.1:6333" }
$isLocalQdrant = $cfgQdrantUrl -match '^https?://(127\.0\.0\.1|localhost)(:\d+)?(/|$)'

if ($cfgSshTunnel) {
    $env:QDRANT_URL = $cfgQdrantUrl
    $env:QDRANT_API_KEY = $cfgQdrantKey
    # Only REST is forwarded; gRPC on 127.0.0.1:6334 would reach the local container instead.
    $env:QDRANT_PREFER_GRPC = "false"
    $qdrantUrl = "$($cfgQdrantUrl.TrimEnd('/'))/readyz"
    if ((Get-HttpStatus $qdrantUrl) -ne 200) {
        Write-Host "Opening the SSH tunnel to Qdrant (its window must stay open)..."
        $tunnelScript = Join-Path $PSScriptRoot "qdrant_tunnel.ps1"
        Start-Process powershell -ArgumentList "-NoExit", "-ExecutionPolicy", "Bypass", "-File", "`"$tunnelScript`"" -WorkingDirectory $root
        Wait-HttpOk $qdrantUrl 60 "Qdrant through the SSH tunnel"
    }
    $qStatus = & curl.exe -s -o NUL -m 15 -w "%{http_code}" -H "api-key: $cfgQdrantKey" "$($cfgQdrantUrl.TrimEnd('/'))/collections"
    if ([int]$qStatus -ne 200) {
        throw "Qdrant through the tunnel returned HTTP $qStatus (check QDRANT_API_KEY in .env)."
    }
    Write-Host "  ok  cloud Qdrant is ready through the SSH tunnel ($cfgQdrantUrl)"
} elseif ($isLocalQdrant) {
    $env:QDRANT_URL = $cfgQdrantUrl
    $env:QDRANT_API_KEY = ""
    $qdrantUrl = "$($cfgQdrantUrl.TrimEnd('/'))/readyz"
    if ((Get-HttpStatus $qdrantUrl) -ne 200) {
        Write-Host "Starting the local Qdrant container..."
        Push-Location $root
        try { & docker compose up -d qdrant } finally { Pop-Location }
        if ($LASTEXITCODE -ne 0) { throw "Could not start Qdrant. Is Docker Desktop running?" }
        Wait-HttpOk $qdrantUrl 120 "Qdrant"
    }
    Write-Host "  ok  local Qdrant is ready"
} else {
    $env:QDRANT_URL = $cfgQdrantUrl
    $env:QDRANT_API_KEY = $cfgQdrantKey
    $qdrantUrl = "$($cfgQdrantUrl.TrimEnd('/'))/collections"
    $qStatus = & curl.exe -s -o NUL -m 15 -w "%{http_code}" -H "api-key: $cfgQdrantKey" $qdrantUrl
    if ([int]$qStatus -ne 200) {
        throw "Remote Qdrant at $cfgQdrantUrl returned HTTP $qStatus (check Firewall port 6333 and QDRANT_API_KEY in .env)."
    }
    Write-Host "  ok  remote Qdrant is ready ($cfgQdrantUrl)"
}

# --- API ---------------------------------------------------------------------------------
if ((Get-HttpStatus "$apiUrl/api/v1/health") -eq 200) {
    Write-Host "API is already running on :8000; reusing it."
} else {
    Write-Host "Starting the API (loading both models takes 1-2 minutes)..."
    $env:SEARCH_ENABLED = "true"
    $env:REQUIRE_LOGIN = "true"
    $env:APP_ENV = "production"
    $env:PYTHONPATH = "packages/retrieval/src"
    $apiCommand = "& '$python' -m uvicorn visualseek_api.main:app " +
        "--app-dir services/api/src --host 127.0.0.1 --port 8000"
    Start-Process powershell -ArgumentList "-NoExit", "-Command", $apiCommand -WorkingDirectory $root
    Wait-HttpOk "$apiUrl/api/v1/health" 300 "API"
}

# These hold however the API was started. An unknown image id is 404 once search is loaded
# and 503 while it is not.
Write-Host "Checking the API..."
Assert-Status "$apiUrl/api/v1/search/info" 401 "search needs a signed-in user (REQUIRE_LOGIN=true)"
Assert-Status "$apiUrl/api/v1/images/$('0' * 64)" 404 "search is loaded (SEARCH_ENABLED=true)"

if ($Expose -eq "api") {
    # The tunnel reaches the API itself, so its docs must be off (APP_ENV=production).
    Assert-Status "$apiUrl/docs" 404 "the API docs are off (APP_ENV=production)"
    Assert-Status "$apiUrl/openapi.json" 404 "the API schema is not exposed"
    Write-Host ""
    Write-Host "API is up for the web on Render. While the tunnel is open: never set REQUIRE_LOGIN=false."
    if ($Tunnel -eq "quick") {
        # The web reads the new address from S3 (API_URL_SOURCE on Render): no rebuild needed for
        # the browser's direct calls. API_PROXY_URL (the fallback rewrite) is still build time.
        $publish = Join-Path $root "scripts\publish_api_url.py"
        Start-Process -NoNewWindow -FilePath $python -ArgumentList "`"$publish`"", "--metrics", "127.0.0.1:20241" -WorkingDirectory $root
        Write-Host "The tunnel address is published to S3 once it answers (scripts\publish_api_url.py)."
        & cloudflared tunnel --metrics 127.0.0.1:20241 --url $apiUrl
    } elseif ($Tunnel -eq "named") {
        Write-Host "Running tunnel '$TunnelName' (its hostname must point to $apiUrl). Ctrl+C closes it."
        & cloudflared tunnel run $TunnelName
    }
    return
}

# --- Web ---------------------------------------------------------------------------------
Push-Location $web
try {
    if (-not $SkipBuild) {
        Write-Host "Building the web app..."
        & npm.cmd run build
        if ($LASTEXITCODE -ne 0) { throw "npm run build failed." }
    }
    $chunks = Get-ChildItem ".next\static" -Recurse -File -Filter *.js
    if ($chunks | Select-String -SimpleMatch "localhost:8000" -List) {
        throw "The build calls localhost:8000. Set NEXT_PUBLIC_API_URL= (empty) in apps\web\.env.production.local and rebuild."
    }
} finally {
    Pop-Location
}

$webCommand = "node node_modules/next/dist/bin/next start --hostname 127.0.0.1 --port 3000"
Start-Process powershell -ArgumentList "-NoExit", "-Command", $webCommand -WorkingDirectory $web
Wait-HttpOk "$webUrl/login" 90 "Web server"

Write-Host "Checking the public surface (through the web server)..."
Assert-Status "$webUrl/api/v1/health" 200 "the web server forwards /api/v1"
Assert-Status "$webUrl/api/v1/search/info" 401 "search stays closed without a token"
Assert-Status "$webUrl/api/v1/search/text" 401 "text search stays closed without a token" "POST"
Assert-Status "$webUrl/api/v1/images/$('0' * 64)" 404 "images are reachable without signing in"
Assert-Status "$webUrl/openapi.json" 307 "the API schema is not exposed"

Write-Host ""
Write-Host "Demo is up: $webUrl"
Write-Host "While a tunnel is open: never set REQUIRE_LOGIN=false (stop the tunnel before running"
Write-Host "bench_latency.py or evaluate_*.py), and close the tunnel after the demo."

# --- Tunnel ------------------------------------------------------------------------------
if ($Tunnel -eq "quick") {
    Write-Host "Opening a quick tunnel; the public address is printed below. Ctrl+C closes it."
    & cloudflared tunnel --url $webUrl
} elseif ($Tunnel -eq "named") {
    Write-Host "Running tunnel '$TunnelName' (its hostname must point to $webUrl). Ctrl+C closes it."
    & cloudflared tunnel run $TunnelName
}
