; Inno Setup script for Deye Widget. Build with:  python build.py

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{6F1B7E2C-4D3A-4C8E-9B51-2A7D0E9C4F13}
AppName=Deye Widget
AppVersion={#AppVersion}
AppVerName=Deye Widget {#AppVersion}
AppPublisher=Chornyi Artem
AppPublisherURL=https://github.com/ArtemYo8283/deye-widget
AppSupportURL=https://github.com/ArtemYo8283/deye-widget/issues
AppUpdatesURL=https://github.com/ArtemYo8283/deye-widget/releases
AppCopyright=Copyright (c) 2026 Chornyi Artem
VersionInfoProductName=Deye Widget
VersionInfoDescription=Deye Widget Setup
VersionInfoVersion={#AppVersion}
VersionInfoTextVersion={#AppVersion}
VersionInfoProductTextVersion={#AppVersion}
DefaultDirName={autopf}\Deye Widget
DefaultGroupName=Deye Widget
DisableProgramGroupPage=yes
OutputDir=dist
OutputBaseFilename=DeyeWidget-Setup-{#AppVersion}
SetupIconFile=build\icon.ico
UninstallDisplayIcon={app}\DeyeWidget.exe
UninstallDisplayName=Deye Widget
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
UsedUserAreasWarning=no
ShowLanguageDialog=auto

[Languages]
Name: "ukrainian"; MessagesFile: "compiler:Languages\Ukrainian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
ukrainian.AutoStart=Запускати разом з Windows
english.AutoStart=Start with Windows
ukrainian.LaunchApp=Запустити Deye Widget
english.LaunchApp=Launch Deye Widget

[Tasks]
Name: "autostart"; Description: "{cm:AutoStart}"
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[Files]
Source: "dist\DeyeWidget\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
; AppUserModelID ties Windows notifications to this Start menu entry
Name: "{autoprograms}\Deye Widget"; Filename: "{app}\DeyeWidget.exe"; AppUserModelID: "DeyeWidget"
Name: "{autodesktop}\Deye Widget"; Filename: "{app}\DeyeWidget.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "DeyeWidget"; ValueData: """{app}\DeyeWidget.exe"""; Tasks: autostart

[Run]
Filename: "{app}\DeyeWidget.exe"; Description: "{cm:LaunchApp}"; Flags: nowait postinstall skipifsilent runasoriginaluser
; silent self-update started by the widget (/RELAUNCH=1): start the new version afterwards
Filename: "{app}\DeyeWidget.exe"; Flags: nowait runasoriginaluser; Check: RelaunchRequested

[UninstallDelete]
Type: filesandordirs; Name: "{userappdata}\DeyeWidget"

[Code]
function RelaunchRequested: Boolean;
begin
  Result := ExpandConstant('{param:relaunch|0}') = '1';
end;

function OpenEvent(dwDesiredAccess: Cardinal; bInheritHandle: Boolean; lpName: String): THandle;
  external 'OpenEventW@kernel32.dll stdcall';
function SetEvent(hEvent: THandle): Boolean;
  external 'SetEvent@kernel32.dll stdcall';
function CloseHandle(hObject: THandle): Boolean;
  external 'CloseHandle@kernel32.dll stdcall';

procedure KillApp;
var
  R: Integer;
  H: THandle;
begin
  { ask the widget to quit cleanly first (it saves history and removes its tray icon), then force }
  H := OpenEvent($0002 { EVENT_MODIFY_STATE }, False, 'Local\DeyeWidgetQuit');
  if H <> 0 then
  begin
    SetEvent(H);
    CloseHandle(H);
    Sleep(2500);
  end;
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/f /im DeyeWidget.exe', '', SW_HIDE, ewWaitUntilTerminated, R);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  KillApp;
  Result := '';
end;

function InitializeUninstall(): Boolean;
begin
  KillApp;
  Result := True;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
  begin
    { the app itself may have enabled autostart / registered its notification id }
    RegDeleteValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'DeyeWidget');
    RegDeleteKeyIncludingSubkeys(HKCU, 'Software\Classes\AppUserModelId\DeyeWidget');
  end;
end;
