; Inno Setup script for the WONBA Windows installer (per-user: no administrator rights needed).
; Build after PyInstaller:  set WONBA_VERSION=0.1.0  &&  ISCC packaging\windows\wonba.iss
#define AppVersion GetEnv("WONBA_VERSION")
#if AppVersion == ""
  #define AppVersion "0.0.0"
#endif
; signing is used only when a certificate is configured in CI (WONBA_SIGN=1 and ISCC /Swonba=...); unsigned otherwise
#define Sign GetEnv("WONBA_SIGN")

[Setup]
AppId={{6B0D9F3E-4C2A-4E8B-9A57-3D1F0C2B7A11}
AppName=WONBA
AppVersion={#AppVersion}
AppPublisher=WONBA
AppPublisherURL=https://s11901963-spec.github.io/wonba/
AppSupportURL=https://github.com/s11901963-spec/wonba/issues
AppUpdatesURL=https://github.com/s11901963-spec/wonba/releases
AppCopyright=Copyright (C) 2026 WONBA
; the installer's own file properties (publisher, product, version) instead of blanks
VersionInfoVersion={#AppVersion}
VersionInfoCompany=WONBA
VersionInfoDescription=WONBA installer (per-user, no administrator rights)
VersionInfoProductName=WONBA
VersionInfoProductVersion={#AppVersion}
VersionInfoCopyright=Copyright (C) 2026 WONBA
UninstallDisplayName=WONBA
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
; nothing starts with Windows and nothing stays behind: the uninstaller removes the app folder and its shortcuts
CloseApplications=yes
#if Sign == "1"
SignTool=wonba
SignedUninstaller=yes
#endif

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
