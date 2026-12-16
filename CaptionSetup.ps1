$ErrorActionPreference='Stop'
$target = Join-Path $env:LOCALAPPDATA 'Slushay-Captions'
$desktop = [Environment]::GetFolderPath('DesktopDirectory')
$shortcut = Join-Path $desktop 'Слушай - 自动字幕.lnk'
if ((Test-Path $target) -or (Test-Path $shortcut)) {throw 'Already installed or folder exists. Existing data preserved.'}
$stage = Join-Path $env:LOCALAPPDATA ('Slushay-stage-'+[guid]::NewGuid())
robocopy $PSScriptRoot $stage /E /XD node_modules __pycache__ uv-cache .pytest_cache /XF *.db *.db-* *.zip *.json.tmp /NFL /NDL /NJH /NJS /NP
if($LASTEXITCODE -ge 8){throw 'Copy failed'}
Push-Location $PSScriptRoot
try {
 & .\backend\.venv\Scripts\python.exe -c "import sqlite3,sys; a=sqlite3.connect('file:data/desktop-copy.db?mode=ro',uri=True); b=sqlite3.connect(sys.argv[1]);a.backup(b);assert b.execute('pragma integrity_check').fetchone()[0]=='ok';b.close()" "$stage\data\slushay.db"
 if($LASTEXITCODE){throw 'Database copy failed'}
}finally{Pop-Location}
Set-Content -Encoding UTF8 -Path "$stage\Open.ps1" -Value ((Get-Content "$stage\Open.ps1" -Raw).Replace('else {8765}','else {8767}'))
Move-Item -LiteralPath $stage -Destination $target
$s=(New-Object -ComObject WScript.Shell).CreateShortcut($shortcut)
$s.TargetPath="$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
$s.Arguments='-NoProfile -ExecutionPolicy RemoteSigned -WindowStyle Hidden -File "'+$target+'\Open.ps1"'
$s.WorkingDirectory=$target
$s.IconLocation="$env:SystemRoot\System32\shell32.dll,116"
$s.Save()
& "$target\Open.ps1"
