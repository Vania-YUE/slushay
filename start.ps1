param(
    [switch]$Rebuild,
    [switch]$Open,
    [switch]$Restart,
    [int]$Port = 8765
)
$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
if ($Restart) {
    $listeners = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    foreach ($l in $listeners) {
        $proc = Get-CimInstance Win32_Process -Filter "ProcessId = $($l.OwningProcess)" -ErrorAction SilentlyContinue
        if ($proc -and $proc.CommandLine -match 'uvicorn\s+app\.main:app|uvicorn\.run\(.app\.main:app') {
            Stop-Process -Id $proc.ProcessId -Force -ErrorAction SilentlyContinue
        }
    }
    Start-Sleep -Milliseconds 600
}
if (!$env:SLUSHAY_DB_PATH -and (Test-Path "$Root\data\desktop-copy.db")) {
    $env:SLUSHAY_DB_PATH = "$Root\data\desktop-copy.db"
}
if ($Rebuild -or -not (Test-Path "$Root\frontend\dist\index.html")) {
    Push-Location "$Root\frontend"
    try {
        if (-not (Test-Path node_modules)) {
            npm.cmd ci
            if ($LASTEXITCODE) {throw "npm ci failed"}
        }
        npm.cmd run build
        if ($LASTEXITCODE) {throw "Frontend build failed"}
    } finally { Pop-Location }
}
Push-Location "$Root\backend"
try {
    $Python = Join-Path $PWD ".venv\Scripts\python.exe"
    if (!(Test-Path $Python) -or !(Test-Path ".venv\Lib\site-packages\youtube_transcript_api") -or !(Test-Path ".venv\Lib\site-packages\yt_dlp") -or !(Test-Path ".venv\Lib\site-packages\faster_whisper") -or !(Test-Path ".venv\Lib\site-packages\pymorphy3") -or !(Test-Path ".venv\Lib\site-packages\razdel")) {
        $Base = "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe"
        $Uv = (Get-Command uv.exe -ErrorAction SilentlyContinue).Source
        if (!$Uv) { $Uv = "$HOME\.local\bin\uv.exe" }
        if (!(Test-Path $Uv)) { throw "Install uv first: https://docs.astral.sh/uv/" }
        if (Test-Path $Base) { & $Uv sync --python $Base }
        else { & $Uv sync }
        if ($LASTEXITCODE) {throw "Backend dependency install failed"}
    }
    $Url = "http://127.0.0.1:$Port"
    Write-Host "Slushay $Url"
    if ($Open) {
        & $Python -c "import threading,webbrowser,uvicorn; threading.Timer(2.0, lambda: webbrowser.open('$Url')).start(); uvicorn.run('app.main:app',host='127.0.0.1',port=$Port)"
    } else {
        & $Python -m uvicorn app.main:app --host 127.0.0.1 --port $Port
    }
} finally { Pop-Location }
