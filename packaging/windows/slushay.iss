; Inno Setup 6 Script for Слушай (Slushay) Windows Desktop Installer
; Build with:
;   ISCC.exe /DAppVersion=1.0.0 /DVariant=Full /DStageDir=build\stage-full /DOutDir=dist slushay.iss

#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif
#ifndef Variant
  #define Variant "Full"
#endif
#ifndef StageDir
  #define StageDir "build\stage-full"
#endif
#ifndef OutDir
  #define OutDir "dist"
#endif

#define AppName "Слушай (Slushay)"
#define AppShortName "Slushay"
#define AppPublisher "Vania-YUE"
#define AppURL "https://github.com/Vania-YUE/slushay"

[Setup]
; Same AppId across Full and Lite so upgrades cleanly replace app files while keeping %LOCALAPPDATA%\Slushay user data
AppId={{8A4E6D31-5B91-4E2A-9F3C-6E2D941C7B10}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion} ({#Variant})
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}/issues
AppUpdatesURL={#AppURL}/releases
DefaultDirName={autopf}\{#AppShortName}
DefaultGroupName={#AppName}
AllowNoIcons=yes
LicenseFile={#StageDir}\LICENSE
OutputDir={#OutDir}
OutputBaseFilename=Slushay-Setup-{#AppVersion}-{#Variant}
SetupIconFile={#StageDir}\slushay.ico
UninstallDisplayIcon={app}\slushay.ico
Compression=lzma2/fast
LZMANumBlockThreads=4
SolidCompression=no
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; Per-user installation by default (no Administrator UAC prompt needed)
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
DisableProgramGroupPage=yes
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a Desktop shortcut / 创建桌面快捷方式"; GroupDescription: "Additional icons / 快捷方式:"

[Files]
; Older --stop kills the installer itself (taskkill /T). Run the new stop code before replacing files.
Source: "{#StageDir}\launcher\slushay_desktop.py"; DestName: "stop_upgrade.py"; Flags: dontcopy
#if Variant == "Full"
; Whisper model weights (~138 MB) are high-entropy and practically incompressible; store raw to speed up builds & installs.
Source: "{#StageDir}\data\whisper-base\model.bin"; DestDir: "{app}\data\whisper-base"; Flags: ignoreversion nocompression
Source: "{#StageDir}\*"; DestDir: "{app}"; Excludes: "__pycache__,*.pyc,data\whisper-base\model.bin"; Flags: ignoreversion recursesubdirs createallsubdirs
#else
Source: "{#StageDir}\*"; DestDir: "{app}"; Excludes: "__pycache__,*.pyc"; Flags: ignoreversion recursesubdirs createallsubdirs
#endif

#if Variant == "Full"
[InstallDelete]
Type: files; Name: "{app}\lite.marker"
#endif

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\launcher\slushay_desktop.py"""; WorkingDir: "{app}"; IconFilename: "{app}\slushay.ico"; Comment: "Local-first Russian & Spanish intensive listening workbench"
Name: "{group}\Stop Slushay Server"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\launcher\slushay_desktop.py"" --stop"; WorkingDir: "{app}"; IconFilename: "{app}\slushay.ico"
Name: "{group}\Uninstall {#AppShortName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\launcher\slushay_desktop.py"""; WorkingDir: "{app}"; IconFilename: "{app}\slushay.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\launcher\slushay_desktop.py"""; WorkingDir: "{app}"; Description: "Launch {#AppName} now / 立即启动 {#AppName}"; Flags: nowait postinstall skipifsilent
; Auto-relaunch silently without opening a duplicate browser tab when triggered by in-app update (/VERYSILENT);
; the already-open Slushay tab detects the upgraded /api/health version and reloads in place.
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\launcher\slushay_desktop.py"" --no-browser"; WorkingDir: "{app}"; Flags: nowait skipifnotsilent

[UninstallRun]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\launcher\slushay_desktop.py"" --stop"; WorkingDir: "{app}"; Flags: runhidden; RunOnceId: "StopSlushayBeforeUninstall"

[Code]
function StopExistingSlushay(): Boolean;
var
  PyPath: string;
  LauncherPath: string;
  ResultCode: Integer;
begin
  Result := True;
  PyPath := ExpandConstant('{app}\python\pythonw.exe');
  LauncherPath := ExpandConstant('{app}\launcher\slushay_desktop.py');
  if FileExists(PyPath) and FileExists(LauncherPath) then
  begin
    ExtractTemporaryFile('stop_upgrade.py');
    if not Exec(PyPath, '-I "' + ExpandConstant('{tmp}\stop_upgrade.py') + '" --stop --preserve-port', ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, ResultCode) or (ResultCode <> 0) then
    begin
      Result := False;
      Exit;
    end;
    Sleep(500);
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if not StopExistingSlushay() then
    Result := 'Please close Slushay and retry setup.';
end;
