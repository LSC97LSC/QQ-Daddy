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
AppVersion=1.4.43
AppPublisher=Qing Audio
VersionInfoVersion=1.4.43.0
DefaultDirName=D:\Program Files\QQ Daddy
DisableDirPage=no
UsePreviousAppDir=no
DefaultGroupName=QQ Daddy
UsePreviousGroup=no
UninstallDisplayIcon={app}\QQ Daddy.exe
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
OutputDir={#Destination}
OutputBaseFilename=QQ-Daddy-1.4.43-Windows-x64-Setup
Compression=lzma2/fast
SolidCompression=no
DiskSpanning=yes
DiskSliceSize=850000000
SlicesPerDisk=1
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
Source: "{#Payload}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#StemEngine}\*"; DestDir: "{app}\Stem Engine"; Excludes: "__pycache__\*,*.pyc,*.pyo,*.lib,*.pdb,*.exp,*.obj,*.a,Lib\site-packages\torch\include\*,Lib\site-packages\torch\share\cmake\*,Lib\site-packages\triton\backends\*"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#SongModels}\5c90dfd2-34c22ccb.th"; DestDir: "{app}\Models\Song"; Flags: ignoreversion
Source: "{#SongModels}\BS-Rofo-SW-Fixed.ckpt"; DestDir: "{app}\Models\Song"; Flags: ignoreversion
Source: "{#SongModels}\BS-Rofo-SW-Fixed.yaml"; DestDir: "{app}\Models\Song"; Flags: ignoreversion
Source: "{#SongModels}\htdemucs_6s.yaml"; DestDir: "{app}\Models\Song"; Flags: ignoreversion
Source: "{#SongModels}\mel_band_roformer_karaoke_aufr33_viperx_sdr_10.1956_config.yaml"; DestDir: "{app}\Models\Song"; Flags: ignoreversion
Source: "{#SongModels}\mel_band_roformer_karaoke_aufr33_viperx_sdr_10.1956.ckpt"; DestDir: "{app}\Models\Song"; Flags: ignoreversion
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
[Code]
function DesktopFolder(Param: String): String;
begin
  { Upgrade an existing personal link in place. }
  if FileExists(ExpandConstant('{userdesktop}\QQ Daddy.lnk')) then
    Result := ExpandConstant('{userdesktop}')
  else
    Result := ExpandConstant('{autodesktop}');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  WMI, Jobs: Variant;
begin
  Result := '';
  WMI := CreateOleObject('WbemScripting.SWbemLocator');
  WMI := WMI.ConnectServer('.', 'root\CIMV2');
  Jobs := WMI.ExecQuery('SELECT Name FROM Win32_Process WHERE Name LIKE ''Cubase%.exe'' OR Name LIKE ''Nuendo%.exe'' OR Name=''QQ AI Daddy.exe'' OR Name=''QQ AI Daddy CLI.exe'' OR Name=''QQ Daddy.exe'' OR Name=''QQ Daddy CLI.exe'' OR Name=''ACE-DAW-Transfer.exe'' OR Name=''ACE-DAW-CLI.exe'' OR Name=''QQ Score Editor.exe'' OR Name=''PrismBridgeWorker.exe''');
  if Jobs.Count > 0 then
    Result := CustomMessage('HostBusy');
end;

procedure RetireStockModel(const Leaf, Digest: String);
var
  P: String;
begin
  P := ExpandConstant('{app}\Models\Song\') + Leaf;
  if FileExists(P) then
    if CompareText(GetSHA256OfFile(P), Digest) = 0 then DeleteFile(P);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  CLI: String;
  Code: Integer;
begin
  if CurStep <> ssPostInstall then Exit;
  CLI := ExpandConstant('{app}\QQ Daddy CLI.exe');
  if not ExecAsOriginalUser(CLI, '--setup-instrument-remote', '', SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
    Log('MIDI Remote setup deferred. Run QQ Daddy CLI --setup-instrument-remote under the DAW user account.');
  if not Exec(CLI, '--check-runtime', '', SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
    RaiseException(CustomMessage('RuntimeFailed'));
  if not ExecAsOriginalUser(CLI, '--retire-registered-ace', '', SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
    RaiseException(CustomMessage('LegacyMsiFailed'));
  if not Exec(CLI, '--finish-legacy-upgrade', '', SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
    RaiseException(CustomMessage('LegacyPortableFailed'));
  RetireStockModel('3_HP-Vocal-UVR.pth', '7d3f9be265b2f2c3d684f23a9905674627c2552e0f6b5f36325cef8dc1f0ff6b');
  RetireStockModel('4_HP-Vocal-UVR.pth', '295d1e1e3a52c17a040a4a6fe390214ad8ca0797f091b7c6d8db97d247a27271');
  RetireStockModel('5_HP-Karaoke-UVR.pth', 'fe00891defbb61f4261500af22f7624f1a3df8dc75fa3998d1aece02e6be4537');
  RetireStockModel('6_HP-Karaoke-UVR.pth', '4ce7eaaa9e56f09366b788aebf6d3a72aec8145692c56f1e090e4e7e2d7ce65f');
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
end;
