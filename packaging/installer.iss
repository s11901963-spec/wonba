; Inno Setup script - per-user install, no administrator rights required.
; Build: ISCC packaging\installer.iss   (after PyInstaller produced dist\wonba)
#define AppVersion "0.1.0"
[Setup]
AppId={{6F1B7D2E-9C41-4E5A-B0E2-7A1D3C9F0B11}
AppName=WONBA
AppVersion={#AppVersion}
AppPublisher=WONBA
DefaultDirName={localappdata}\Programs\WONBA
DefaultGroupName=WONBA
PrivilegesRequired=lowest
OutputDir=..\dist\installer
OutputBaseFilename=WONBA-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
DisableProgramGroupPage=yes
UninstallDisplayName=WONBA

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\wonba\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\WONBA"; Filename: "{app}\wonba.exe"; Parameters: "serve"
Name: "{group}\WONBA doctor"; Filename: "{app}\wonba.exe"; Parameters: "doctor"
Name: "{group}\Uninstall WONBA"; Filename: "{uninstallexe}"
Name: "{userdesktop}\WONBA"; Filename: "{app}\wonba.exe"; Parameters: "serve"; Tasks: desktopicon

[Run]
Filename: "{app}\wonba.exe"; Parameters: "serve"; Description: "Start WONBA"; Flags: nowait postinstall skipifsilent
