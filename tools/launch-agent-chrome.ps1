param(
    [int]$Port = 9333,
    [string]$ProfileDir = (Join-Path $env:USERPROFILE 'ChromeAgentProfile')
)

$candidates = @(
    (Join-Path ${env:ProgramFiles} 'Google\Chrome\Application\chrome.exe'),
    (Join-Path ${env:ProgramFiles(x86)} 'Google\Chrome\Application\chrome.exe'),
    (Join-Path ${env:LocalAppData} 'Google\Chrome\Application\chrome.exe')
)

$chromeExe = $candidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $chromeExe) {
    $cmd = Get-Command chrome.exe -ErrorAction SilentlyContinue
    if ($cmd) { $chromeExe = $cmd.Source }
}

if (-not $chromeExe) {
    Write-Error "Could not locate chrome.exe in Program Files, LocalAppData, or PATH."
    exit 1
}

if (-not (Test-Path $ProfileDir)) {
    New-Item -ItemType Directory -Path $ProfileDir -Force | Out-Null
}

Write-Host "Starting Chrome with CDP on http://127.0.0.1:$Port (profile: $ProfileDir)..."
Start-Process -FilePath $chromeExe -ArgumentList @(
    "--remote-debugging-port=$Port",
    "--user-data-dir=$ProfileDir"
)

$versionUrl = "http://127.0.0.1:$Port/json/version"
$ready = $false
for ($i = 0; $i -lt 15; $i++) {
    Start-Sleep -Milliseconds 400
    try {
        $resp = Invoke-RestMethod -Uri $versionUrl -TimeoutSec 2
        if ($resp.Browser) {
            Write-Host "Chrome CDP ready: $($resp.Browser) at http://127.0.0.1:$Port" -ForegroundColor Green
            $ready = $true
            break
        }
    } catch {
        # keep polling briefly until Chrome binds the port
    }
}

if (-not $ready) {
    Write-Warning "Chrome launched, but http://127.0.0.1:$Port/json/version did not respond yet. Log in once if prompted and verify port $Port."
}

Write-Host ""
Write-Host "Next step (if OpenClaw phoebe gateway isn't running yet):" -ForegroundColor Cyan
Write-Host "  openclaw --profile phoebe gateway run"
