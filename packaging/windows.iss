#ifndef Payload
  #error Specify /DPayload=<portable folder>
#endif
#ifndef AraBundle
  #error Specify /DAraBundle=<validated VST3 bundle>
#endif
#ifndef Destination
  #error Specify /DDestination=<installer output>
#endif
[Setup]
AppId={{82903194-D52C-4127-ACA4-CC925EC33C11}
AppName=QQ Daddy
AppVersion=1.4.64
AppPublisher=Qing Audio
VersionInfoVersion=1.4.64.0
DefaultDirName={code:PreviousLocation}
AppendDefaultDirName=no
DisableDirPage=no
UsePreviousAppDir=no
DefaultGroupName=QQ Daddy
UsePreviousGroup=no
UninstallDisplayIcon={app}\QQ Daddy.exe
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
#ifdef PairTest
PrivilegesRequired=lowest
Uninstallable=no
#else
PrivilegesRequired=admin
#endif
OutputDir={#Destination}
OutputBaseFilename=QQ-Daddy-1.4.64-Windows-x64-Setup
Compression=lzma2/fast
SolidCompression=no
ArchiveExtraction=full
CloseApplications=no
RestartApplications=no
WizardStyle=modern
LanguageDetectionMethod=none
UsePreviousLanguage=no
ShowLanguageDialog=yes
SetupIconFile=..\App\assets\qq-ai-daddy.ico
[Languages]
Name: "chinesesimplified"; MessagesFile: "Inno\ChineseSimplified.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"
[CustomMessages]
chinesesimplified.CheckingStems=正在检查分轨资源
english.CheckingStems=Checking stem resources
chinesesimplified.KeepStems=将复用兼容的分轨资源。首次安装请将本体和 Resources 安装到同一目录。
english.KeepStems=Compatible resources will be reused. Install both components in the same folder.
chinesesimplified.CannotPrepare=无法在目标目录准备资源，请检查目录权限和可用空间。
english.CannotPrepare=Check free space and write permission in the installation folder.
chinesesimplified.MissingParts=分轨资源缺失或校验失败。请把以下文件放入安装器旁的 StemResources 文件夹，再继续。升级时请先确认选择了原安装目录。
english.MissingParts=Missing or damaged stem resources. Check the install location or put these files in StemResources beside Setup before continuing.
chinesesimplified.BodyOnly=QQ Daddy 本体已安装。请接着运行 QQ Daddy Resources 安装程序，并使用同一安装目录。资源安装完成后即可使用分轨。
english.BodyOnly=The app is installed. Run QQ Daddy Resources Setup in this same folder to enable stem separation.
chinesesimplified.ResourcesOnly=分轨资源已安装。请将 QQ Daddy 本体安装到同一目录。
english.ResourcesOnly=Resources installed. Install the QQ Daddy app in this same folder.
chinesesimplified.HostBusy=请先保存工程，退出正在运行的 DAW 或 QQ Daddy，再继续安装。
english.HostBusy=Save your project and close the running DAW or QQ Daddy before continuing.
chinesesimplified.RuntimeFailed=QQ Daddy 未通过运行检查。
english.RuntimeFailed=QQ Daddy did not pass its runtime check.
chinesesimplified.LegacyMsiFailed=旧版 ACE-DAW 卸载失败。请重新运行安装程序。
english.LegacyMsiFailed=Setup could not uninstall the earlier ACE-DAW MSI. Run Setup again.
chinesesimplified.LegacyPortableFailed=旧版 ACE-DAW 便携程序文件清理失败。请重新运行安装程序。
english.LegacyPortableFailed=Setup could not remove the earlier ACE-DAW portable program files. Run Setup again.
[Dirs]
Name: "{app}\Scores"; Permissions: users-modify; Flags: uninsneveruninstall
Name: "{app}\Models\Song"; Permissions: users-modify
[Files]
Source: "{#StemInclude}\qqd-verify.txt"; Flags: dontcopy

Source: "{#Payload}\*"; DestDir: "{app}"; Excludes: "\Models\DrumSep5\*,\Models\DrumSep6\*,\Models\Song\*,\Stem Engine\*"; Flags: ignoreversion recursesubdirs createallsubdirs
#ifndef PairTest
Source: "{#AraBundle}\Contents\x86_64-win\QQ Daddy.vst3"; DestDir: "{commoncf64}\VST3\QQ Daddy.vst3\Contents\x86_64-win"; Flags: ignoreversion
Source: "{#AraBundle}\Contents\Resources\moduleinfo.json"; DestDir: "{commoncf64}\VST3\QQ Daddy.vst3\Contents\Resources"; Flags: ignoreversion
[Icons]
Name: "{code:DesktopFolder}\QQ Daddy"; Filename: "{app}\QQ Daddy.exe"; WorkingDir: "{app}"; IconFilename: "{app}\QQ Daddy.exe"
Name: "{group}\QQ Daddy"; Filename: "{app}\QQ Daddy.exe"
Name: "{group}\QQ Score Editor"; Filename: "{app}\QQ Score Editor.exe"
[Registry]
Root: HKA; Subkey: "Software\Classes\.qqscore\OpenWithProgids"; ValueType: string; ValueName: "QingAudio.QQScore"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\.qqscore"; ValueType: string; ValueData: "QingAudio.QQScore"; Flags: createvalueifdoesntexist uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\QingAudio.QQScore"; ValueType: string; ValueData: "QQ Daddy Score"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\QingAudio.QQScore\shell\open\command"; ValueType: string; ValueData: """{app}\QQ Score Editor.exe"" ""%1"""
#endif
[Code]
#include "windows-location.iss"
#include AddBackslash(StemInclude) + "stem-scan.iss"
function DesktopFolder(Param: String): String;
begin
  { Upgrade an existing personal link in place. }
  if FileExists(ExpandConstant('{userdesktop}\QQ Daddy.lnk')) then
    Result := ExpandConstant('{userdesktop}')
  else
    Result := ExpandConstant('{autodesktop}');
end;

var StemProgress: TOutputMarqueeProgressWizardPage;

procedure InitializeWizard;
begin
  StemProgress := CreateOutputMarqueeProgressPage(CustomMessage('CheckingStems'), CustomMessage('KeepStems'));
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  WMI, Jobs: Variant;
begin
  Result := '';
  Log('QQ Daddy chosen directory = ' + WizardDirValue);
#ifdef PairTest
  if Pos('{#PairTest}\', WizardDirValue) <> 1 then begin Result := 'Destination outside isolated test directory'; Exit; end;
#else
  WMI := CreateOleObject('WbemScripting.SWbemLocator');
  WMI := WMI.ConnectServer('.', 'root\CIMV2');
  Jobs := WMI.ExecQuery('SELECT Name FROM Win32_Process WHERE Name LIKE ''Cubase%.exe'' OR Name LIKE ''Nuendo%.exe'' OR Name LIKE ''QQ Host%.exe'' OR Name LIKE ''QQHost%.exe'' OR Name LIKE ''Studio One%.exe'' OR Name LIKE ''ACE Studio%.exe'' OR Name LIKE ''REAPER%.exe'' OR Name LIKE ''Ableton Live%.exe'' OR Name LIKE ''Bitwig%.exe'' OR Name=''FL64.exe'' OR Name=''PluginDoctor.exe'' OR Name=''QQ AI Daddy.exe'' OR Name=''QQ AI Daddy CLI.exe'' OR Name=''QQ Daddy.exe'' OR Name=''QQ Daddy CLI.exe'' OR Name=''ACE-DAW-Transfer.exe'' OR Name=''ACE-DAW-CLI.exe'' OR Name=''QQ Score Editor.exe'' OR Name=''PrismBridgeWorker.exe''');
  if Jobs.Count > 0 then
    Result := CustomMessage('HostBusy')
  else
#endif
  begin
    StemProgress.Show;
    try
      StemProgress.Animate;
      Result := CheckStemFiles;
    finally
      StemProgress.Hide;
    end;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  CLI: String;
  Code: Integer;
begin
  if CurStep <> ssPostInstall then Exit;
  CLI := ExpandConstant('{app}\QQ Daddy CLI.exe');
  if HaveResources then begin
    if not Exec(CLI, '--check-runtime', '', SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
      RaiseException(CustomMessage('RuntimeFailed'));
  end else begin
    Log('Resources are not yet installed in this folder. Install QQ Daddy Resources separately.');
    if not SaveStringToFile(ExpandConstant('{tmp}\body-check.json'), '{"op":"instrument.help"}',False) then
      RaiseException(CustomMessage('RuntimeFailed'));
    if not Exec(CLI, ExpandConstant('--project-api "{tmp}\body-check.json"'), '', SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
      RaiseException(CustomMessage('RuntimeFailed'));
  end;
#ifndef PairTest
  if not ExecAsOriginalUser(CLI, '--setup-instrument-remote', '', SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
    Log('MIDI Remote setup deferred. Run QQ Daddy CLI --setup-instrument-remote under the DAW user account.');
  if not ExecAsOriginalUser(CLI, '--retire-registered-ace', '', SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
    RaiseException(CustomMessage('LegacyMsiFailed'));
  if not Exec(CLI, '--finish-legacy-upgrade', '', SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
    RaiseException(CustomMessage('LegacyPortableFailed'));
  { Exact legacy program files only. Existing scores and other files stay in place. }
  if FileExists(ExpandConstant('{app}\QQ Daddy.exe')) then begin
    DeleteFile(ExpandConstant('{app}\QQ AI Daddy.exe'));
    DeleteFile(ExpandConstant('{app}\QQ AI Daddy CLI.exe'));
    DeleteFile(ExpandConstant('{app}\_internal\prism-archive-host.exe'));
    DeleteFile(ExpandConstant('{app}\_internal\PrismBridgeWorker.exe'));
    DeleteFile(ExpandConstant('{commoncf64}\VST3\QQ Daddy.vst3\Contents\Resources\PrismBridgeWorker.exe'));
  end;
  if FileExists(ExpandConstant('{commoncf64}\VST3\QQ Daddy.vst3\Contents\x86_64-win\QQ Daddy.vst3'))
    and FileExists(ExpandConstant('{commoncf64}\VST3\QQ AI Daddy.vst3\Contents\x86_64-win\QQ AI Daddy.vst3')) then begin
    DeleteFile(ExpandConstant('{commoncf64}\VST3\QQ AI Daddy.vst3\Contents\x86_64-win\QQ AI Daddy.vst3'));
    DeleteFile(ExpandConstant('{commoncf64}\VST3\QQ AI Daddy.vst3\Contents\Resources\PrismBridgeWorker.exe'));
    DeleteFile(ExpandConstant('{commoncf64}\VST3\QQ AI Daddy.vst3\Contents\Resources\moduleinfo.json'));
    RemoveDir(ExpandConstant('{commoncf64}\VST3\QQ AI Daddy.vst3\Contents\x86_64-win'));
    RemoveDir(ExpandConstant('{commoncf64}\VST3\QQ AI Daddy.vst3\Contents\Resources'));
    RemoveDir(ExpandConstant('{commoncf64}\VST3\QQ AI Daddy.vst3\Contents'));
    RemoveDir(ExpandConstant('{commoncf64}\VST3\QQ AI Daddy.vst3'));
  end;
  DeleteFile(ExpandConstant('{autoprograms}\QQ AI Daddy\QQ AI Daddy.lnk'));
  DeleteFile(ExpandConstant('{autoprograms}\QQ AI Daddy\QQ Score Editor.lnk'));
  RemoveDir(ExpandConstant('{autoprograms}\QQ AI Daddy'));
#endif
  RememberLocation;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if (CurPageID = wpFinished) and not HaveResources then
    WizardForm.FinishedLabel.Caption := CustomMessage('BodyOnly');
end;
