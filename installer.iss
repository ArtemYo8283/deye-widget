; Inno Setup script for Deye Widget. Build with:  python build.py

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{6F1B7E2C-4D3A-4C8E-9B51-2A7D0E9C4F13}
AppName=Deye Widget
AppVersion={#AppVersion}
AppVerName=Deye Widget {#AppVersion}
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

[UninstallDelete]
Type: filesandordirs; Name: "{userappdata}\DeyeWidget"

[Code]
procedure KillApp;
var
  R: Integer;
begin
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
