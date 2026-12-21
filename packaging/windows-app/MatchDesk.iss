#define AppName "MatchDesk"
#define AppVersion "1.5.6.78"

[Setup]
AppId={{D895679C-C169-4E71-9115-C74AC036383B}
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={autopf}\MatchDesk
DefaultGroupName=MatchDesk
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
MinVersion=10.0
OutputBaseFilename=MatchDesk-Windows-x64-Setup
SetupIconFile=..\..\flutter\windows\runner\resources\app_icon.ico
Compression=lzma2
CloseApplications=yes
RestartApplications=no

[Files]
Source: "{#MatchDeskAppDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{commonprograms}\MatchDesk"; Filename: "{app}\rustdesk.exe"; WorkingDir: "{app}"

[Run]
Filename: "{app}\rustdesk.exe"; Description: "{cm:LaunchProgram,MatchDesk}"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent
