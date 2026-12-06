; Inno Setup script for the WONBA Windows installer (per-user: no administrator rights needed).
; Build after PyInstaller:  set WONBA_VERSION=0.1.0  &&  ISCC packaging\windows\wonba.iss
#define AppVersion GetEnv("WONBA_VERSION")
#if AppVersion == ""
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6B0D9F3E-4C2A-4E8B-9A57-3D1F0C2B7A11}
AppName=WONBA
AppVersion={#AppVersion}
AppPublisher=WONBA
DefaultDirName={localappdata}\Programs\WONBA
DefaultGroupName=WONBA
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\..\dist
OutputBaseFilename=WONBA-Windows-x64-Setup
SetupIconFile=..\assets\wonba.ico
UninstallDisplayIcon={app}\WONBA.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
#if FileExists(CompilerPath + "Languages\Arabic.isl")
Name: "arabic"; MessagesFile: "compiler:Languages\Arabic.isl"
#endif
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\..\dist\WONBA\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\WONBA"; Filename: "{app}\WONBA.exe"
Name: "{group}\{cm:UninstallProgram,WONBA}"; Filename: "{uninstallexe}"
Name: "{userdesktop}\WONBA"; Filename: "{app}\WONBA.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\WONBA.exe"; Description: "{cm:LaunchProgram,WONBA}"; Flags: nowait postinstall skipifsilent
