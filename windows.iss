; NEXORA for Windows: one file, no administrator needed. What a factory tells NEXORA is kept in %LOCALAPPDATA%\NEXORA and stays when the program goes.
#ifndef Version
  #define Version "0.0.0"
#endif
[Setup]
AppId={{6E3B1C52-6C0B-4B0E-9D0B-7F2B0B5C9A11}
AppName=NEXORA
AppVersion={#Version}
AppVerName=NEXORA {#Version}
AppPublisher=NEXORA
AppPublisherURL=https://s11901963-spec.github.io/wonba/
DefaultDirName={localappdata}\Programs\NEXORA
DisableProgramGroupPage=yes
DisableDirPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputBaseFilename=NEXORA-Setup
OutputDir=dist
SetupIconFile=build\app\nexora.ico
UninstallDisplayIcon={app}\app\nexora.ico
WizardStyle=modern
WizardSmallImageFile=build\wizard-small.bmp
WizardImageFile=build\wizard.bmp
Compression=lzma2/max
SolidCompression=yes
LZMAUseSeparateProcess=yes
CloseApplications=no
ShowLanguageDialog=auto

[Languages]
Name: "ar"; MessagesFile: "{#ArabicFile}"
Name: "en"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
ar.Desktop=ضع أيقونة على سطح المكتب
en.Desktop=Put an icon on the desktop
ar.Begin=شغّل NEXORA تلقائيًا مع الكمبيوتر
en.Begin=Start NEXORA with the computer
ar.Open=افتح NEXORA الآن
en.Open=Open NEXORA now
ar.Stop=إيقاف NEXORA
en.Stop=Stop NEXORA
ar.Kept=أُزيل البرنامج. بيانات مصنعك باقية في المجلد:%n%1%n%nاحذف المجلد بنفسك إذا لم تعد تريدها.
en.Kept=The program is gone. Your factory's data is still in the folder:%n%1%n%nDelete the folder yourself if you no longer want it.

[Tasks]
Name: "desktop"; Description: "{cm:Desktop}"
Name: "begin"; Description: "{cm:Begin}"

[InstallDelete]
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{app}\packages"
Type: filesandordirs; Name: "{app}\python"

[Files]
Source: "build\*"; DestDir: "{app}"; Excludes: "*.bmp"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\NEXORA"; Filename: "{app}\python\pythonw.exe"; Parameters: "-m nexora.desktop start"; WorkingDir: "{app}"; IconFilename: "{app}\app\nexora.ico"
Name: "{autoprograms}\{cm:Stop}"; Filename: "{app}\python\pythonw.exe"; Parameters: "-m nexora.desktop stop"; WorkingDir: "{app}"; IconFilename: "{app}\app\nexora.ico"
Name: "{autodesktop}\NEXORA"; Filename: "{app}\python\pythonw.exe"; Parameters: "-m nexora.desktop start"; WorkingDir: "{app}"; IconFilename: "{app}\app\nexora.ico"; Tasks: desktop

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: "-m nexora.desktop autostart-on"; WorkingDir: "{app}"; Flags: runhidden; Tasks: begin
Filename: "{app}\python\pythonw.exe"; Parameters: "-m nexora.desktop start"; WorkingDir: "{app}"; Description: "{cm:Open}"; Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "{app}\python\pythonw.exe"; Parameters: "-m nexora.desktop stop"; WorkingDir: "{app}"; Flags: runhidden; RunOnceId: "stop"
Filename: "{app}\python\pythonw.exe"; Parameters: "-m nexora.desktop autostart-off"; WorkingDir: "{app}"; Flags: runhidden; RunOnceId: "autostart"

[UninstallDelete]
Type: filesandordirs; Name: "{app}"

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var Code: Integer;
begin
  // An older copy may be running: it is stopped first, because its files are about to be replaced.
  if FileExists(ExpandConstant('{app}\python\pythonw.exe')) then
    Exec(ExpandConstant('{app}\python\pythonw.exe'), '-m nexora.desktop stop', ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, Code);
  Result := '';
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if (Step = usPostUninstall) and DirExists(ExpandConstant('{localappdata}\NEXORA')) and not UninstallSilent then
    MsgBox(FmtMessage(CustomMessage('Kept'), [ExpandConstant('{localappdata}\NEXORA')]), mbInformation, MB_OK);
end;
