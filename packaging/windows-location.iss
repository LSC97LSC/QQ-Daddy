function PreviousLocation(Param: String): String;
var
  Folder: String;
begin
  Folder := '';
#ifdef PairTest
  Folder := GetIniString('Install','Directory','','{#PairTest}\state.ini');
  if Folder = '' then Folder := GetIniString('Install','Legacy','','{#PairTest}\state.ini');
#else
  if not RegQueryStringValue(HKLM64,'Software\Qing Audio\QQ Daddy','LastInstallDir',Folder) or (Folder = '') then
    RegQueryStringValue(HKLM64,'Software\Microsoft\Windows\CurrentVersion\Uninstall\{82903194-D52C-4127-ACA4-CC925EC33C11}_is1','InstallLocation',Folder);
#endif
  if (Folder = '') or (ExtractFileDrive(Folder) = '') or not DirExists(AddBackslash(ExtractFileDrive(Folder))) then begin
    if DirExists('D:\') then Folder := 'D:\Program Files\QQ Daddy'
    else Folder := ExpandConstant('{autopf}\QQ Daddy');
  end;
  Result := RemoveBackslashUnlessRoot(Folder);
  Log('QQ Daddy default directory = ' + Result);
end;

procedure RememberLocation;
begin
#ifdef PairTest
  if not SetIniString('Install','Directory',ExpandConstant('{app}'),'{#PairTest}\state.ini') then
#else
  if not RegWriteStringValue(HKLM64,'Software\Qing Audio\QQ Daddy','LastInstallDir',ExpandConstant('{app}')) then
#endif
    Log('Could not store the QQ Daddy installation directory.');
end;
