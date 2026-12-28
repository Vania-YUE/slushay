<#
.SYNOPSIS
  Build self-contained Windows desktop installers (Full and/or Lite) for Slushay.

.DESCRIPTION
  Produces relocatable standalone Python 3.12 + React dist + FastAPI bundles, runs an
  isolated smoke test against each bundle, compiles Inno Setup installers (if ISCC.exe
  is available), and writes SHA256SUMS.txt into packaging/windows/dist/.

.EXAMPLE
  .\packaging\windows\build_windows.ps1 -Variant Both -Version 1.0.0
#>
param(
    [ValidateSet("Full", "Lite", "Both")]
    [string]$Variant = "Both",
    [string]$Version = "0.1.0",
    [switch]$SkipFrontendBuild,
    [switch]$SkipSmokeTest,
    [switch]$SkipInstaller,
    [switch]$EmitZip
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$PackRoot = $PSScriptRoot
$BuildRoot = Join-Path $PackRoot "build"
$DistRoot = Join-Path $PackRoot "dist"

New-Item -ItemType Directory -Force -Path $BuildRoot, $DistRoot | Out-Null

function Resolve-Uv {
    $cmd = Get-Command uv -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $fallback = Join-Path $HOME ".local\bin\uv.exe"
    if (Test-Path $fallback) { return $fallback }
    throw "uv is required. Install from https://docs.astral.sh/uv/"
}

function Resolve-Iscc {
    $cmd = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    foreach ($candidate in @(
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        "C:\Program Files\Inno Setup 6\ISCC.exe",
        (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe")
    )) {
        if (Test-Path $candidate) { return $candidate }
    }
    return $null
}

function Ensure-FrontendDist {
    $distIndex = Join-Path $RepoRoot "frontend\dist\index.html"
    if ($SkipFrontendBuild -and (Test-Path $distIndex)) {
        Write-Host "[Build] Reusing existing frontend/dist"
        return
    }
    Write-Host "[Build] Building frontend production bundle..."
    Push-Location (Join-Path $RepoRoot "frontend")
    try {
        if (-not (Test-Path "node_modules")) {
            npm.cmd ci
            if ($LASTEXITCODE -ne 0) { throw "npm ci failed" }
        }
        npm.cmd run build
        if ($LASTEXITCODE -ne 0) { throw "npm run build failed" }
    } finally {
        Pop-Location
    }
}

function Ensure-ManagedPython312([string]$UvExe) {
    Write-Host "[Build] Ensuring standalone relocatable Python 3.12 via uv..."
    & $UvExe python install 3.12 | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "uv python install 3.12 failed" }
    $pyExe = (& $UvExe python find --managed-python 3.12).Trim()
    if (-not (Test-Path $pyExe)) {
        throw "Failed to locate managed standalone Python 3.12: $pyExe"
    }
    $pyDir = Split-Path $pyExe -Parent
    Write-Host "[Build] Standalone Python directory: $pyDir"
    return $pyDir
}

function Ensure-Lexicons([string]$UvExe) {
    $stressDb = Join-Path $RepoRoot "data\ru_stress_lexicon.db"
    $glossDb = Join-Path $RepoRoot "data\ru_gloss_lexicon.db"
    if ((Test-Path $stressDb) -and (Test-Path $glossDb)) {
        Write-Host "[Build] Found pre-built offline Russian lexicons in data/"
        return
    }
    Write-Host "[Build] Compiling offline Russian stress & gloss lexicons (OpenRussian CC BY-SA 4.0)..."
    $pyExe = (& $UvExe python find --managed-python 3.12).Trim()
    & $pyExe (Join-Path $RepoRoot "backend\scripts\build_ru_stress_lexicon.py")
    if ($LASTEXITCODE -ne 0) { throw "Failed to build offline Russian lexicons" }
}

function Build-Variant([string]$TargetVariant, [string]$UvExe, [string]$StandalonePyDir, [string]$IsccExe) {
    Write-Host ""
    Write-Host "============================================================"
    Write-Host "[Build] Staging Windows $TargetVariant bundle (v$Version)"
    Write-Host "============================================================"

    $stageDir = Join-Path $BuildRoot ("stage-" + $TargetVariant.ToLower())
    if (Test-Path $stageDir) {
        Remove-Item -Recurse -Force $stageDir
    }
    New-Item -ItemType Directory -Force -Path $stageDir | Out-Null

    # 1. Copy standalone relocatable Python runtime
    $stagePy = Join-Path $stageDir "python"
    Write-Host "[Stage:$TargetVariant] Copying standalone Python 3.12 runtime..."
    Copy-Item -Path $StandalonePyDir -Destination $stagePy -Recurse -Force

    # Trim heavy stdlib modules unused by Slushay (saves ~35-45 MB)
    foreach ($trim in @(
        "tcl",
        "Lib\tkinter",
        "Lib\idlelib",
        "Lib\test",
        "Lib\turtledemo",
        "Lib\ensurepip",
        "Lib\lib2to3",
        "include",
        "libs"
    )) {
        $p = Join-Path $stagePy $trim
        if (Test-Path $p) { Remove-Item -Recurse -Force $p }
    }

    # 2. Extract dependencies from backend/pyproject.toml and install into staged Python
    $stagePyExe = Join-Path $stagePy "python.exe"
    $reqFile = Join-Path $BuildRoot ("requirements-" + $TargetVariant.ToLower() + ".txt")
    $skipAsr = if ($TargetVariant -eq "Lite") { "1" } else { "0" }
    $pyprojectPath = Join-Path $RepoRoot "backend\pyproject.toml"
    & $stagePyExe -c "import pathlib, tomllib; deps = tomllib.loads(pathlib.Path(r'$pyprojectPath').read_text('utf-8'))['project']['dependencies']; skip = '$skipAsr' == '1'; deps = [d for d in deps if not (skip and d.lower().startswith('faster-whisper'))]; pathlib.Path(r'$reqFile').write_text('\n'.join(deps) + '\n', encoding='utf-8')"
    if ($LASTEXITCODE -ne 0) { throw "Failed to parse backend/pyproject.toml" }

    # Remove EXTERNALLY-MANAGED marker from our private bundled copy so uv pip can install into it
    $extManaged = Join-Path $stagePy "Lib\EXTERNALLY-MANAGED"
    if (Test-Path $extManaged) { Remove-Item -Force $extManaged }

    Write-Host "[Stage:$TargetVariant] Installing Python dependencies..."
    & $UvExe pip install --python $stagePyExe --break-system-packages --link-mode=copy --no-cache -r $reqFile
    if ($LASTEXITCODE -ne 0) { throw "uv pip install failed for $TargetVariant" }

    # Prune __pycache__ and test folders inside site-packages to reduce installer size
    $sitePkgs = Join-Path $stagePy "Lib\site-packages"
    Get-ChildItem -Path $stagePy -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue |
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Get-ChildItem -Path $sitePkgs -Recurse -Directory -Include "tests", "test" -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -notmatch 'pymorphy3' } |
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

    # 3. Copy backend app, scripts, frontend dist, desktop launcher, and legal files
    Write-Host "[Stage:$TargetVariant] Copying Slushay app files..."
    $stageBackend = Join-Path $stageDir "backend"
    New-Item -ItemType Directory -Force -Path (Join-Path $stageBackend "scripts"), (Join-Path $stageDir "frontend"), (Join-Path $stageDir "launcher"), (Join-Path $stageDir "data") | Out-Null

    Copy-Item -Path (Join-Path $RepoRoot "backend\app") -Destination (Join-Path $stageBackend "app") -Recurse -Force
    Get-ChildItem -Path (Join-Path $stageBackend "app") -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue |
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Copy-Item -Path (Join-Path $RepoRoot "backend\scripts\build_ru_stress_lexicon.py") -Destination (Join-Path $stageBackend "scripts\build_ru_stress_lexicon.py") -Force
    Copy-Item -Path (Join-Path $RepoRoot "frontend\dist") -Destination (Join-Path $stageDir "frontend\dist") -Recurse -Force
    Copy-Item -Path (Join-Path $PackRoot "slushay_desktop.py") -Destination (Join-Path $stageDir "launcher\slushay_desktop.py") -Force

    foreach ($doc in @("LICENSE", "COMMERCIAL_LICENSE.md", "THIRD_PARTY_LICENSES.md", "README.md", "README.zh-CN.md")) {
        $srcDoc = Join-Path $RepoRoot $doc
        if (Test-Path $srcDoc) { Copy-Item -Path $srcDoc -Destination (Join-Path $stageDir $doc) -Force }
    }

    # 4. Generate Windows ICO from app PNG icons
    & $stagePyExe (Join-Path $PackRoot "make_ico.py") --out (Join-Path $stageDir "slushay.ico") `
        (Join-Path $RepoRoot "frontend\public\slushay-192.png") `
        (Join-Path $RepoRoot "frontend\public\slushay-512.png")
    if ($LASTEXITCODE -ne 0) { throw "Failed to generate slushay.ico" }

    # 5. Variant-specific payload & build metadata (used by built-in auto-updater)
    $buildMeta = @{
        version = $Version
        variant = $TargetVariant
        install_mode = "windows_installer"
    } | ConvertTo-Json -Depth 3
    Set-Content -Path (Join-Path $stageDir "build_meta.json") -Value $buildMeta -Encoding UTF8
    if ($TargetVariant -eq "Full") {
        Ensure-Lexicons $UvExe
        # Pin the multilingual model. Copy only runtime assets, never user cache metadata.
        $modelDir = Join-Path $stageDir "data\whisper-base"
        New-Item -ItemType Directory -Force -Path $modelDir | Out-Null
        $modelFiles = @("config.json", "model.bin", "tokenizer.json", "vocabulary.txt")
        $snapshot = & $stagePyExe -c "from huggingface_hub import snapshot_download; print(snapshot_download('Systran/faster-whisper-base',revision='ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66',allow_patterns=['config.json','model.bin','tokenizer.json','vocabulary.txt']))"
        if ($LASTEXITCODE -ne 0) { throw "Whisper base model unavailable" }
        foreach ($file in $modelFiles) {
            Copy-Item -LiteralPath (Join-Path $snapshot $file) -Destination $modelDir
        }
        if ((Get-FileHash (Join-Path $modelDir "model.bin")).Hash -ne "D01C3014881C9C6F3133C182F3D2887EB6CA1C789A7538C5C007196857A0A6A9") {
            throw "Unexpected Whisper base model hash"
        }
        Copy-Item -LiteralPath (Join-Path $PackRoot "WHISPER-LICENSE.txt") -Destination $modelDir
        Copy-Item -Path (Join-Path $RepoRoot "data\ru_stress_lexicon.db") -Destination (Join-Path $stageDir "data\ru_stress_lexicon.db") -Force
        Copy-Item -Path (Join-Path $RepoRoot "data\ru_gloss_lexicon.db") -Destination (Join-Path $stageDir "data\ru_gloss_lexicon.db") -Force
        $srcDicts = Join-Path $RepoRoot "data\dicts"
        if (Test-Path $srcDicts) {
            $dictFiles = Get-ChildItem -Path $srcDicts -File -Filter "*.db" -ErrorAction SilentlyContinue
            if ($dictFiles) {
                $dstDicts = Join-Path $stageDir "data\dicts"
                New-Item -ItemType Directory -Force -Path $dstDicts | Out-Null
                foreach ($df in $dictFiles) {
                    Copy-Item -Path $df.FullName -Destination (Join-Path $dstDicts $df.Name) -Force
                }
                Write-Host "[Stage:$TargetVariant] Bundled offline dict packs: $(($dictFiles.Name) -join ', ')"
            }
        }
    } else {
        Set-Content -Path (Join-Path $stageDir "lite.marker") -Value "Lite variant: local faster-whisper disabled by default" -Encoding UTF8
    }

    # 6. Automated isolated smoke test
    if (-not $SkipSmokeTest) {
        Write-Host "[Stage:$TargetVariant] Running isolated bundle smoke test..."
        & $stagePyExe (Join-Path $PackRoot "smoke_test_bundle.py") --stage-dir $stageDir --variant $TargetVariant
        if ($LASTEXITCODE -ne 0) { throw "Smoke test FAILED for $TargetVariant bundle" }
    }

    $stageSizeMB = [math]::Round(((Get-ChildItem -Path $stageDir -Recurse -File | Measure-Object -Property Length -Sum).Sum / 1MB), 1)
    Write-Host "[Stage:$TargetVariant] Uncompressed stage size: $stageSizeMB MB"

    # 7. Compile Inno Setup installer (.exe)
    if (-not $SkipInstaller) {
        if ($IsccExe) {
            Write-Host "[Installer:$TargetVariant] Compiling Inno Setup installer via $IsccExe..."
            & $IsccExe `
                "/DAppVersion=$Version" `
                "/DVariant=$TargetVariant" `
                "/DStageDir=$stageDir" `
                "/DOutDir=$DistRoot" `
                (Join-Path $PackRoot "slushay.iss")
            if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed for $TargetVariant" }
        } else {
            Write-Warning "Inno Setup 6 (ISCC.exe) not found on this machine. Install via 'winget install JRSoftware.InnoSetup' or let GitHub Actions compile the .exe."
        }
    }

    if ($EmitZip) {
        $zipPath = Join-Path $DistRoot "Slushay-Portable-$Version-$TargetVariant-win64.zip"
        if (Test-Path $zipPath) { Remove-Item -Force $zipPath }
        Write-Host "[Zip:$TargetVariant] Creating portable archive $zipPath..."
        Compress-Archive -Path (Join-Path $stageDir "*") -DestinationPath $zipPath -CompressionLevel Optimal
    }
}

$uvExe = Resolve-Uv
$isccExe = Resolve-Iscc
Ensure-FrontendDist
$standalonePyDir = Ensure-ManagedPython312 $uvExe

$variants = if ($Variant -eq "Both") { @("Full", "Lite") } else { @($Variant) }
foreach ($v in $variants) {
    Build-Variant -TargetVariant $v -UvExe $uvExe -StandalonePyDir $standalonePyDir -IsccExe $isccExe
}

# Write SHA256SUMS.txt for current version's produced artifacts in dist/
$artifacts = Get-ChildItem -Path $DistRoot -File | Where-Object {
    $_.Extension -in @(".exe", ".zip") -and $_.Name -like "*$Version*"
} | Sort-Object Name
if ($artifacts) {
    $lines = foreach ($a in $artifacts) {
        $hash = (Get-FileHash -Path $a.FullName -Algorithm SHA256).Hash.ToLower()
        "$hash  $($a.Name)"
    }
    $sumsPath = Join-Path $DistRoot "SHA256SUMS.txt"
    Set-Content -Path $sumsPath -Value $lines -Encoding ASCII
    Write-Host ""
    Write-Host "[Build] Generated ${sumsPath}:"
    Get-Content $sumsPath | ForEach-Object { Write-Host "  $_" }
}
