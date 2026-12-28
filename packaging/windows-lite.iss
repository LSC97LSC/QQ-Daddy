[Setup]
AppId={{00482BD6-5A84-41EB-9E51-BA5A42770837}
AppName=QQ Daddy Lite
AppVersion=1.5.19
VersionInfoVersion=1.5.19.0
AppPublisher=Qing Audio
DefaultDirName=D:\Program Files\QQ Daddy Lite
DisableDirPage=no
UsePreviousAppDir=yes
DefaultGroupName=QQ Daddy Lite
ArchitecturesInstallIn64BitMode=x64compatible
ArchitecturesAllowed=x64compatible
PrivilegesRequired=admin
OutputDir={#Destination}
OutputBaseFilename=QQ-Daddy-Lite-1.5.19-Windows-x64-Setup
Compression=lzma2/fast
SolidCompression=yes
ChangesEnvironment=yes
CloseApplications=no
RestartApplications=no
WizardStyle=modern
LanguageDetectionMethod=none
UsePreviousLanguage=no
ShowLanguageDialog=yes
SetupIconFile=..\App\assets\qq-ai-daddy.ico
UninstallDisplayIcon={app}\QQ Daddy Lite.exe
[Languages]
Name: "chinesesimplified"; MessagesFile: "Inno\ChineseSimplified.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"
[Dirs]
Name: "{app}\Scores"; Permissions: users-modify; Flags: uninsneveruninstall
[Files]
Source: "{#Payload}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#AraBundle}\Contents\*"; DestDir: "{commoncf64}\VST3\QQ Daddy.vst3\Contents"; Flags: ignoreversion recursesubdirs createallsubdirs uninsneveruninstall; Check: InstallShared
[Icons]
Name: "{autodesktop}\QQ Daddy Lite"; Filename: "{app}\QQ Daddy Lite.exe"; WorkingDir: "{app}"
Name: "{group}\QQ Daddy Lite"; Filename: "{app}\QQ Daddy Lite.exe"
[Code]
const
  FullKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{82903194-D52C-4127-ACA4-CC925EC33C11}_is1';
function InstallShared: Boolean;
var
  Dir: String;
begin
  Result := not (RegQueryStringValue(HKLM64, FullKey, 'InstallLocation', Dir) and FileExists(AddBackslash(Dir) + 'QQ Daddy CLI.exe'));
end;
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  WMI, Jobs: Variant;
begin
  Result := '';
  WMI := CreateOleObject('WbemScripting.SWbemLocator');
  WMI := WMI.ConnectServer('.', 'root\CIMV2');
  Jobs := WMI.ExecQuery('SELECT Name FROM Win32_Process WHERE Name LIKE ''Cubase%.exe'' OR Name LIKE ''Nuendo%.exe'' OR Name LIKE ''QQ Host%.exe'' OR Name LIKE ''QQHost%.exe'' OR Name LIKE ''ACE Studio%.exe'' OR Name LIKE ''Studio One%.exe'' OR Name LIKE ''QQ Daddy%.exe'' OR Name=''QQ Score Editor.exe''');
  if Jobs.Count > 0 then
    if ActiveLanguage = 'english' then Result := 'Save your work and close your audio host and QQ Daddy.' else Result := '请保存工程并退出音频宿主和 QQ Daddy。';
end;
procedure CurStepChanged(Step: TSetupStep);
var Current, Target: String;
begin
  if (Step = ssPostInstall) and InstallShared then begin
    Target := ExpandConstant('{app}\QQ Daddy CLI.exe');
    if (not RegQueryStringValue(HKCU, 'Environment', 'QQ_DADDY_ANALYZER', Current)) or (Current = '') then
      RegWriteStringValue(HKCU, 'Environment', 'QQ_DADDY_ANALYZER', Target);
  end;
end;
procedure CurUninstallStepChanged(Step: TUninstallStep);
var Current, Target, Installed, Packed: String;
begin
  if Step = usUninstall then begin
    Target := ExpandConstant('{app}\QQ Daddy CLI.exe');
    if RegQueryStringValue(HKCU, 'Environment', 'QQ_DADDY_ANALYZER', Current) and (CompareText(Current, Target) = 0) then
      RegDeleteValue(HKCU, 'Environment', 'QQ_DADDY_ANALYZER');
    Installed := ExpandConstant('{commoncf64}\VST3\QQ Daddy.vst3\Contents\');
    Packed := ExpandConstant('{app}\Plug-ins\QQ Daddy.vst3\Contents\');
    if InstallShared and FileExists(Installed + 'x86_64-win\QQ Daddy.vst3') and FileExists(Packed + 'x86_64-win\QQ Daddy.vst3') then
      if GetSHA256OfFile(Installed + 'x86_64-win\QQ Daddy.vst3') = GetSHA256OfFile(Packed + 'x86_64-win\QQ Daddy.vst3') then begin
        DeleteFile(Installed + 'x86_64-win\QQ Daddy.vst3');
        if FileExists(Installed + 'Resources\moduleinfo.json') and FileExists(Packed + 'Resources\moduleinfo.json') then
          if GetSHA256OfFile(Installed + 'Resources\moduleinfo.json') = GetSHA256OfFile(Packed + 'Resources\moduleinfo.json') then
            DeleteFile(Installed + 'Resources\moduleinfo.json');
      end;
  end;
end;
