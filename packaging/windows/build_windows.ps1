<#
.SYNOPSIS
  Build self-contained Windows desktop installers (Full and/or Lite) and/or lightweight
  incremental app-patch bundles for Slushay.

.DESCRIPTION
  Produces relocatable standalone Python 3.12 + React dist + FastAPI bundles (reusing a
  deps_hash-keyed Python runtime cache for 5-10x faster rebuilds), emits a ~3 MB
  Slushay-AppPatch-<version>.zip + patch-manifest.json for fast in-app updates, runs an
  isolated smoke test against each bundle, compiles Inno Setup installers (if ISCC.exe
  is available), and writes SHA256SUMS.txt into packaging/windows/dist/.

.EXAMPLE
  .\packaging\windows\build_windows.ps1 -Variant Both -Version 1.0.13
.EXAMPLE
  .\packaging\windows\build_windows.ps1 -PatchOnly -Version 1.0.13
#>
param(
    [ValidateSet("Full", "Lite", "Both")]
    [string]$Variant = "Both",
    [string]$Version = "0.1.0",
    [switch]$SkipFrontendBuild,
    [switch]$SkipSmokeTest,
    [switch]$SkipInstaller,
    [switch]$PatchOnly,
    [switch]$SkipPatch,
    [switch]$CleanPythonCache,
    [switch]$EmitZip
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$PackRoot = $PSScriptRoot
$BuildRoot = Join-Path $PackRoot "build"
$DistRoot = Join-Path $PackRoot "dist"
$PyCacheRoot = Join-Path $BuildRoot "python-cache"
$Utf8NoBom = [System.Text.UTF8Encoding]::new($false)

New-Item -ItemType Directory -Force -Path $BuildRoot, $DistRoot, $PyCacheRoot | Out-Null

function Write-Utf8NoBom([string]$Path, [string]$Content) {
    [System.IO.File]::WriteAllText($Path, $Content, $Utf8NoBom)
}

function Invoke-RobocopySync([string]$Src, [string]$Dst, [string[]]$ExtraArgs = @()) {
    New-Item -ItemType Directory -Force -Path $Dst | Out-Null
    $argsList = @($Src, $Dst, "/MIR", "/MT:16", "/R:2", "/W:1", "/NFL", "/NDL", "/NJH", "/NJS", "/NP") + $ExtraArgs
    & robocopy @argsList | Out-Null
    # Robocopy exit codes 0..7 indicate success (bits 0..2 = copied/extra/mismatched)
    if ($LASTEXITCODE -ge 8) {
        throw "robocopy failed ($LASTEXITCODE): $Src -> $Dst"
    }
}

function Get-VariantDepsInfo([string]$PyExe, [string]$TargetVariant) {
    $skipAsr = if ($TargetVariant -eq "Lite") { "1" } else { "0" }
    $pyprojectPath = Join-Path $RepoRoot "backend\pyproject.toml"
    $pyCode = @"
import hashlib, json, pathlib, tomllib
deps = tomllib.loads(pathlib.Path(r'$pyprojectPath').read_text('utf-8'))['project']['dependencies']
skip = '$skipAsr' == '1'
filtered = sorted(d.strip() for d in deps if d.strip() and not (skip and d.strip().lower().startswith('faster-whisper')))
canonical = 'python=3.12\n' + '\n'.join(filtered) + '\n'
deps_hash = hashlib.sha256(canonical.encode('utf-8')).hexdigest()[:16]
print(json.dumps({'deps': filtered, 'deps_hash': deps_hash}, ensure_ascii=False))
"@
    $raw = (& $PyExe -c $pyCode) -join "`n"
    if ($LASTEXITCODE -ne 0) { throw "Failed to parse backend/pyproject.toml for $TargetVariant" }
    return ($raw | ConvertFrom-Json)
}

function Resolve-AnyPython([string]$UvExe) {
    $venvPy = Join-Path $RepoRoot "backend\.venv\Scripts\python.exe"
    if (Test-Path $venvPy) { return $venvPy }
    $managed = (& $UvExe python find --managed-python 3.12 2>$null)
    if ($LASTEXITCODE -eq 0 -and $managed -and (Test-Path $managed.Trim())) {
        return $managed.Trim()
    }
    $pyCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($pyCmd) { return $pyCmd.Source }
    throw "Python 3.12 interpreter required"
}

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

function Ensure-CachedPythonRuntime([string]$TargetVariant, [string]$UvExe, [string]$StandalonePyDir, [object]$DepsInfo) {
    $depsHash = $DepsInfo.deps_hash
    $cacheDir = Join-Path $PyCacheRoot ("{0}-{1}" -f $TargetVariant.ToLower(), $depsHash)
    $readyMarker = Join-Path $cacheDir ".ready"

    if ($CleanPythonCache -and (Test-Path $cacheDir)) {
        Write-Host "[Cache:$TargetVariant] -CleanPythonCache specified; rebuilding cached Python runtime..."
        Remove-Item -Recurse -Force $cacheDir
    }

    if ((Test-Path $readyMarker) -and (Test-Path (Join-Path $cacheDir "python.exe"))) {
        Write-Host "[Cache:$TargetVariant] Reusing cached Python 3.12 runtime (deps_hash=$depsHash)"
        return $cacheDir
    }

    if (Test-Path $cacheDir) {
        Remove-Item -Recurse -Force $cacheDir
    }
    Write-Host "[Cache:$TargetVariant] Building Python 3.12 runtime cache (deps_hash=$depsHash)..."
    Invoke-RobocopySync -Src $StandalonePyDir -Dst $cacheDir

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
        $p = Join-Path $cacheDir $trim
        if (Test-Path $p) { Remove-Item -Recurse -Force $p }
    }

    $cachePyExe = Join-Path $cacheDir "python.exe"
    $reqFile = Join-Path $BuildRoot ("requirements-" + $TargetVariant.ToLower() + ".txt")
    Write-Utf8NoBom -Path $reqFile -Content (($DepsInfo.deps -join "`n") + "`n")

    # Remove EXTERNALLY-MANAGED marker from our private bundled copy so uv pip can install into it
    $extManaged = Join-Path $cacheDir "Lib\EXTERNALLY-MANAGED"
    if (Test-Path $extManaged) { Remove-Item -Force $extManaged }

    Write-Host "[Cache:$TargetVariant] Installing Python dependencies (using uv local wheel cache)..."
    & $UvExe pip install --python $cachePyExe --break-system-packages --link-mode=copy -r $reqFile
    if ($LASTEXITCODE -ne 0) { throw "uv pip install failed for $TargetVariant" }

    # Prune __pycache__ and test folders inside site-packages to reduce installer size
    $sitePkgs = Join-Path $cacheDir "Lib\site-packages"
    Get-ChildItem -Path $cacheDir -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue |
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Get-ChildItem -Path $sitePkgs -Recurse -Directory -Include "tests", "test" -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -notmatch 'pymorphy3' } |
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

    Write-Utf8NoBom -Path $readyMarker -Content $depsHash
    return $cacheDir
}

function Build-AppPatch([string]$PyExe) {
    Write-Host ""
    Write-Host "============================================================"
    Write-Host "[Patch] Building lightweight incremental app patch (v$Version)"
    Write-Host "============================================================"

    $fullDeps = Get-VariantDepsInfo -PyExe $PyExe -TargetVariant "Full"
    $liteDeps = Get-VariantDepsInfo -PyExe $PyExe -TargetVariant "Lite"
    $patchName = "Slushay-AppPatch-$Version.zip"
    $patchPath = Join-Path $DistRoot $patchName
    $manifestPath = Join-Path $DistRoot "patch-manifest.json"

    $buildPatchPy = @"
import hashlib, json, pathlib, zipfile

repo = pathlib.Path(r'$RepoRoot')
pack = pathlib.Path(r'$PackRoot')
patch_path = pathlib.Path(r'$patchPath')
manifest_path = pathlib.Path(r'$manifestPath')
version = '$Version'
patch_name = '$patchName'
deps_hashes = {'Full': '$($fullDeps.deps_hash)', 'Lite': '$($liteDeps.deps_hash)'}

entries: list[tuple[str, pathlib.Path]] = []

def add_tree(src_root: pathlib.Path, arc_prefix: str):
    if not src_root.is_dir():
        raise FileNotFoundError(f'Missing required directory: {src_root}')
    for p in sorted(src_root.rglob('*')):
        if not p.is_file():
            continue
        rel = p.relative_to(src_root)
        if '__pycache__' in rel.parts or p.suffix.lower() in ('.pyc', '.pyo'):
            continue
        entries.append((f'{arc_prefix}/{rel.as_posix()}', p))

add_tree(repo / 'backend' / 'app', 'backend/app')
add_tree(repo / 'frontend' / 'dist', 'frontend/dist')

script_file = repo / 'backend' / 'scripts' / 'build_ru_stress_lexicon.py'
if script_file.is_file():
    entries.append(('backend/scripts/build_ru_stress_lexicon.py', script_file))

for launcher_name in ('slushay_desktop.py', 'apply_patch.py'):
    lp = pack / launcher_name
    if not lp.is_file():
        raise FileNotFoundError(f'Missing launcher script: {lp}')
    entries.append((f'launcher/{launcher_name}', lp))

for doc in ('LICENSE', 'COMMERCIAL_LICENSE.md', 'THIRD_PARTY_LICENSES.md', 'README.md', 'README.zh-CN.md'):
    dp = repo / doc
    if dp.is_file():
        entries.append((doc, dp))

inner_manifest = {
    'schema': 1,
    'version': version,
    'patch_asset': patch_name,
    'deps_hashes': deps_hashes,
    'min_launcher_schema': 1,
}

tmp_patch = patch_path.with_suffix('.zip.tmp')
with zipfile.ZipFile(tmp_patch, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
    for arc_name, src_file in sorted(entries, key=lambda x: x[0]):
        zf.write(src_file, arcname=arc_name)
    zf.writestr('patch_manifest.json', json.dumps(inner_manifest, indent=2, ensure_ascii=False) + '\n')

tmp_patch.replace(patch_path)

sha = hashlib.sha256(patch_path.read_bytes()).hexdigest().lower()
size = patch_path.stat().st_size
sidecar = {
    **inner_manifest,
    'patch_size': size,
    'patch_sha256': sha,
}
manifest_path.write_text(json.dumps(sidecar, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
print(f'[Patch] Built {patch_name} ({size / (1024 * 1024):.2f} MB, sha256={sha[:12]}..., Full={deps_hashes["Full"]}, Lite={deps_hashes["Lite"]})')
"@
    & $PyExe -c $buildPatchPy
    if ($LASTEXITCODE -ne 0) { throw "Failed to build incremental app patch" }
}

function Build-Variant([string]$TargetVariant, [string]$UvExe, [string]$StandalonePyDir, [string]$IsccExe) {
    Write-Host ""
    Write-Host "============================================================"
    Write-Host "[Build] Staging Windows $TargetVariant bundle (v$Version)"
    Write-Host "============================================================"

    $stageDir = Join-Path $BuildRoot ("stage-" + $TargetVariant.ToLower())
    New-Item -ItemType Directory -Force -Path $stageDir | Out-Null

    $standalonePyExe = Join-Path $StandalonePyDir "python.exe"
    $depsInfo = Get-VariantDepsInfo -PyExe $standalonePyExe -TargetVariant $TargetVariant
    $depsHash = $depsInfo.deps_hash

    # 1 & 2. Sync cached standalone Python 3.12 runtime + dependencies
    $cachedPyDir = Ensure-CachedPythonRuntime -TargetVariant $TargetVariant -UvExe $UvExe -StandalonePyDir $StandalonePyDir -DepsInfo $depsInfo
    $stagePy = Join-Path $stageDir "python"
    $extStamp = Join-Path $BuildRoot ("stage-" + $TargetVariant.ToLower() + ".pyhash")
    $currentPyStamp = if (Test-Path $extStamp) { (Get-Content -Raw $extStamp).Trim() } else { "" }
    if ($CleanPythonCache -or $currentPyStamp -ne $depsHash -or -not (Test-Path (Join-Path $stagePy "python.exe"))) {
        Write-Host "[Stage:$TargetVariant] Syncing cached Python 3.12 runtime into stage..."
        Invoke-RobocopySync -Src $cachedPyDir -Dst $stagePy -ExtraArgs @("/XF", ".ready")
        Write-Utf8NoBom -Path $extStamp -Content $depsHash
    } else {
        Write-Host "[Stage:$TargetVariant] Reusing up-to-date staged Python 3.12 runtime (deps_hash=$depsHash)"
    }
    $stagePyExe = Join-Path $stagePy "python.exe"

    # 3. Sync backend app, scripts, frontend dist, desktop launcher, patch applier, and legal files
    Write-Host "[Stage:$TargetVariant] Syncing Slushay app files..."
    $stageBackend = Join-Path $stageDir "backend"
    $stageLauncher = Join-Path $stageDir "launcher"
    New-Item -ItemType Directory -Force -Path (Join-Path $stageBackend "scripts"), (Join-Path $stageDir "frontend"), $stageLauncher, (Join-Path $stageDir "data") | Out-Null

    Invoke-RobocopySync -Src (Join-Path $RepoRoot "backend\app") -Dst (Join-Path $stageBackend "app") -ExtraArgs @("/XD", "__pycache__", "/XF", "*.pyc", "*.pyo")
    Copy-Item -Path (Join-Path $RepoRoot "backend\scripts\build_ru_stress_lexicon.py") -Destination (Join-Path $stageBackend "scripts\build_ru_stress_lexicon.py") -Force
    Invoke-RobocopySync -Src (Join-Path $RepoRoot "frontend\dist") -Dst (Join-Path $stageDir "frontend\dist")

    # Clean launcher directory before copying so no stale launcher artifacts remain
    Get-ChildItem -Path $stageLauncher -Force -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Copy-Item -Path (Join-Path $PackRoot "slushay_desktop.py") -Destination (Join-Path $stageLauncher "slushay_desktop.py") -Force
    Copy-Item -Path (Join-Path $PackRoot "apply_patch.py") -Destination (Join-Path $stageLauncher "apply_patch.py") -Force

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
    $buildMeta = ([ordered]@{
        version = $Version
        variant = $TargetVariant
        install_mode = "windows_installer"
        deps_hash = $depsHash
        patch_schema = 1
    } | ConvertTo-Json -Depth 3) + "`n"
    Write-Utf8NoBom -Path (Join-Path $stageDir "build_meta.json") -Content $buildMeta

    # Remove stale marker from previous runs before applying variant-specific files
    $liteMarker = Join-Path $stageDir "lite.marker"
    if ($TargetVariant -eq "Full") {
        if (Test-Path $liteMarker) { Remove-Item -Force $liteMarker }
        Ensure-Lexicons $UvExe
        # Pin the multilingual model. Skip re-copy if already staged with expected hash.
        $modelDir = Join-Path $stageDir "data\whisper-base"
        New-Item -ItemType Directory -Force -Path $modelDir | Out-Null
        $expectedModelHash = "D01C3014881C9C6F3133C182F3D2887EB6CA1C789A7538C5C007196857A0A6A9"
        $stagedModelBin = Join-Path $modelDir "model.bin"
        $modelAlreadyStaged = (Test-Path $stagedModelBin) -and ((Get-FileHash $stagedModelBin).Hash -eq $expectedModelHash) -and (Test-Path (Join-Path $modelDir "config.json")) -and (Test-Path (Join-Path $modelDir "tokenizer.json")) -and (Test-Path (Join-Path $modelDir "vocabulary.txt"))
        if (-not $modelAlreadyStaged) {
            $modelFiles = @("config.json", "model.bin", "tokenizer.json", "vocabulary.txt")
            $snapshot = & $stagePyExe -c "from huggingface_hub import snapshot_download; print(snapshot_download('Systran/faster-whisper-base',revision='ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66',allow_patterns=['config.json','model.bin','tokenizer.json','vocabulary.txt']))"
            if ($LASTEXITCODE -ne 0) { throw "Whisper base model unavailable" }
            foreach ($file in $modelFiles) {
                Copy-Item -LiteralPath (Join-Path $snapshot $file) -Destination $modelDir -Force
            }
            if ((Get-FileHash $stagedModelBin).Hash -ne $expectedModelHash) {
                throw "Unexpected Whisper base model hash"
            }
        } else {
            Write-Host "[Stage:$TargetVariant] Reusing verified staged Whisper base model"
        }
        Copy-Item -LiteralPath (Join-Path $PackRoot "WHISPER-LICENSE.txt") -Destination $modelDir -Force

        foreach ($lexName in @("ru_stress_lexicon.db", "ru_gloss_lexicon.db")) {
            $srcLex = Join-Path $RepoRoot ("data\" + $lexName)
            $dstLex = Join-Path $stageDir ("data\" + $lexName)
            $needCopy = (-not (Test-Path $dstLex)) -or ((Get-Item $srcLex).Length -ne (Get-Item $dstLex).Length) -or ((Get-Item $srcLex).LastWriteTimeUtc -ne (Get-Item $dstLex).LastWriteTimeUtc)
            if ($needCopy) {
                Copy-Item -Path $srcLex -Destination $dstLex -Force
            }
        }

        $srcDicts = Join-Path $RepoRoot "data\dicts"
        $dstDicts = Join-Path $stageDir "data\dicts"
        $packs = @("dabruks", "freedict_rus_eng", "ecdict", "oewn_en", "wiktionary_en_zh", "wiktionary_es_en", "wiktionary_es_zh")
        foreach ($pack in $packs) {
            $path = Join-Path $srcDicts "$pack.db"
            if (!(Test-Path -LiteralPath $path -PathType Leaf) -or !(Get-Item -LiteralPath $path).Length) {
                throw "Full requires offline dictionary: $path"
            }
        }
        Invoke-RobocopySync -Src $srcDicts -Dst $dstDicts -ExtraArgs @("*.db")
        Write-Host "[Stage:Full] Bundled offline dict packs: $($packs -join ', ')"
    } else {
        # Ensure Lite stage has empty data/
        $stageData = Join-Path $stageDir "data"
        if (Test-Path $stageData) {
            Get-ChildItem -Path $stageData -Force -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
        }
        Write-Utf8NoBom -Path $liteMarker -Content "Lite variant: local faster-whisper disabled by default`n"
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
Ensure-FrontendDist

if ($PatchOnly) {
    $pyExe = Resolve-AnyPython $uvExe
    Build-AppPatch -PyExe $pyExe
} else {
    $isccExe = Resolve-Iscc
    $standalonePyDir = Ensure-ManagedPython312 $uvExe

    $variants = if ($Variant -eq "Both") { @("Full", "Lite") } else { @($Variant) }
    foreach ($v in $variants) {
        Build-Variant -TargetVariant $v -UvExe $uvExe -StandalonePyDir $standalonePyDir -IsccExe $isccExe
    }

    if (-not $SkipPatch) {
        Build-AppPatch -PyExe (Join-Path $standalonePyDir "python.exe")
    }
}

# Write SHA256SUMS.txt for current version's produced artifacts in dist/
$artifacts = @(Get-ChildItem -Path $DistRoot -File | Where-Object {
    ($_.Extension -in @(".exe", ".zip") -and $_.Name -like "*$Version*") -or
    (-not $SkipPatch -and $_.Name -eq "patch-manifest.json")
} | Sort-Object Name)
if ($artifacts) {
    $lines = foreach ($a in $artifacts) {
        $hash = (Get-FileHash -Path $a.FullName -Algorithm SHA256).Hash.ToLower()
        "$hash  $($a.Name)"
    }
    $sumsPath = Join-Path $DistRoot "SHA256SUMS.txt"
    Write-Utf8NoBom -Path $sumsPath -Content (($lines -join "`n") + "`n")
    Write-Host ""
    Write-Host "[Build] Generated ${sumsPath}:"
    Get-Content $sumsPath | ForEach-Object { Write-Host "  $_" }
}
