$ErrorActionPreference='Stop'
$port = if ($PSScriptRoot -eq (Join-Path $env:LOCALAPPDATA "Slushay")) {8766} else {8767}
$url="http://127.0.0.1:$port/"
function Test-SlushayReady {
 try {return (Invoke-RestMethod ($url+'api/health') -TimeoutSec 2).service -eq 'slushay'}catch{return $false}
}
if (!(Test-SlushayReady)) {
 Start-Process powershell.exe -WindowStyle Hidden -WorkingDirectory $PSScriptRoot -ArgumentList @('-NoProfile','-ExecutionPolicy','RemoteSigned','-File','.\start.ps1','-Port',$port)
 for($i=0;$i -lt 40;$i++){Start-Sleep -Milliseconds 500;if(Test-SlushayReady){break}}
}
if(Test-SlushayReady){Start-Process -FilePath "$env:ProgramFiles\Google\Chrome\Application\chrome.exe" -ArgumentList $url -WindowStyle Normal}else{(New-Object -ComObject WScript.Shell).Popup('Slushay startup failed. Run Start-Slushay.cmd to see details.')}




