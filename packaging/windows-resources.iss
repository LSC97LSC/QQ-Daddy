#ifndef Destination
  #error Specify /DDestination=<installer output>
#endif
[Setup]
AppId={{DC99C152-B1ED-4A08-AAD6-90CCB5D761AE}
AppName=QQ Daddy Resources
AppVersion=1.5.15
AppPublisher=Qing Audio
VersionInfoVersion=1.5.15.0
DefaultDirName={code:PreviousLocation}
AppendDefaultDirName=no
DisableDirPage=no
UsePreviousAppDir=no
Uninstallable=no
DefaultGroupName=QQ Daddy
UsePreviousGroup=no

ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
#ifdef PairTest
PrivilegesRequired=lowest
#else
PrivilegesRequired=admin
#endif
OutputDir={#Destination}
OutputBaseFilename=QQ-Daddy-Resources-1.0.0-Installer-1.5.15-Windows-x64-Setup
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
chinesesimplified.KeepStems=本体和分轨资源可以安装到不同的磁盘。安装器将复用已验证的分轨资源。
english.KeepStems=The app and resources may use different drives. Matching stem resources will be reused.
chinesesimplified.CannotPrepare=无法在目标目录准备资源，请检查目录权限和可用空间。
english.CannotPrepare=Check free space and write permission in the installation folder.
chinesesimplified.MissingParts=分轨资源缺失或校验失败。请把以下文件放入安装器旁的 StemResources 文件夹，再继续。升级时请先确认选择了原安装目录。
english.MissingParts=Missing or damaged stem resources. Check the install location or put these files in StemResources beside Setup before continuing.
chinesesimplified.BodyOnly=QQ Daddy 本体已安装。请连接分轨资源盘，或运行本版 QQ Daddy Resources 安装程序，单独选择资源位置。
english.BodyOnly=The app is installed. Connect the resource drive or run the matching Resources installer to choose a resource folder.
chinesesimplified.ResourcesOnly=分轨资源已安装并记住位置。请安装本版 QQ Daddy 本体，可另选磁盘。
english.ResourcesOnly=Resource location saved. Install the matching QQ Daddy app on the drive of your choice.
chinesesimplified.HostBusy=请先保存工程，退出正在运行的 DAW 或 QQ Daddy，再继续安装。
english.HostBusy=Save your project and close the running DAW or QQ Daddy before continuing.
chinesesimplified.RuntimeFailed=QQ Daddy 未通过运行检查。
english.RuntimeFailed=QQ Daddy did not pass its runtime check.
chinesesimplified.LegacyMsiFailed=旧版 ACE-DAW 卸载失败。请重新运行安装程序。
english.LegacyMsiFailed=Setup could not uninstall the earlier ACE-DAW MSI. Run Setup again.
chinesesimplified.LegacyPortableFailed=旧版 ACE-DAW 便携程序文件清理失败。请重新运行安装程序。
english.LegacyPortableFailed=Setup could not remove the earlier ACE-DAW portable program files. Run Setup again.
[Dirs]
Name: "{app}\Models\Song"; Permissions: users-modify
[Files]
Source: "{#StemInclude}\qqd-verify.txt"; Flags: dontcopy
#include AddBackslash(StemInclude) + "stem-files.iss"
[Code]
#define ResourceSetup
#include "windows-location.iss"
#include "windows-parts.iss"
#include AddBackslash(StemInclude) + "stem-scan.iss"
#include AddBackslash(StemInclude) + "stem-code.iss"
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
      if Result = '' then Result := CheckArchives;
    finally
      StemProgress.Hide;
    end;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep <> ssPostInstall then Exit;
  ClearJoined;
  CheckStemFiles;
  if not HaveResources then RaiseException(CustomMessage('RuntimeFailed'));
  RememberLocation;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if (CurPageID = wpFinished) and not FileExists(AddBackslash(PreviousApp) + 'QQ Daddy.exe') then
    WizardForm.FinishedLabel.Caption := CustomMessage('ResourcesOnly');
end;
