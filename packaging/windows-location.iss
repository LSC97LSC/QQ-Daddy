{ One application and one independently relocatable stem installation. }
function ReadLocation(Name: String): String;
begin
  Result := '';
#ifdef PairTest
  Result := GetIniString('Install',Name,'','{#PairTest}\state.ini');
#else
  if not RegQueryStringValue(HKLM64,'Software\Qing Audio\QQ Daddy',Name,Result) then Result := '';
#endif
  if ExtractFileDrive(Result) = '' then Result := '';
  if Result <> '' then Result := RemoveBackslashUnlessRoot(Result);
end;

procedure WriteLocation(Name, Folder: String);
begin
#ifdef PairTest
  if not SetIniString('Install',Name,Folder,'{#PairTest}\state.ini') then
#else
  if not RegWriteStringValue(HKLM64,'Software\Qing Audio\QQ Daddy',Name,Folder) then
#endif
    RaiseException(CustomMessage('CannotPrepare'));
end;

function PreviousApp: String;
begin
  Result := ReadLocation('LastInstallDir');
  if Result = '' then begin
#ifdef PairTest
    Result := ReadLocation('Legacy');
#else
    RegQueryStringValue(HKLM64,'Software\Microsoft\Windows\CurrentVersion\Uninstall\{82903194-D52C-4127-ACA4-CC925EC33C11}_is1','InstallLocation',Result);
#endif
  end;
  if ExtractFileDrive(Result) = '' then begin
    if DirExists('D:\') then Result := 'D:\Program Files\QQ Daddy'
    else Result := ExpandConstant('{autopf}\QQ Daddy');
  end;
  Result := RemoveBackslashUnlessRoot(Result);
end;

function PreviousLocation(Param: String): String;
begin
  Result := '';
#ifdef ResourceSetup
  Result := ReadLocation('StemResourcesDir');
#endif
  if Result = '' then Result := PreviousApp;
  Log('QQ Daddy default directory = ' + Result);
end;

function StemDirectory: String;
begin
#ifdef ResourceSetup
  Result := WizardDirValue;
#else
  Result := ReadLocation('StemResourcesDir');
  if Result = '' then begin
    Result := WizardDirValue;
    if not FileExists(AddBackslash(Result) + 'Stem Engine\python.exe') and
       FileExists(AddBackslash(PreviousApp) + 'Stem Engine\python.exe') then Result := PreviousApp;
  end;
#endif
  Log('QQ Daddy resources = ' + Result);
end;

procedure RememberLocation;
var Old, NewPath: String;
begin
  NewPath := ExpandConstant('{app}');
#ifdef ResourceSetup
  Old := ReadLocation('StemResourcesDir');
  if Old = '' then Old := PreviousApp;
  if (CompareText(Old,NewPath) <> 0) and DirExists(AddBackslash(Old) + 'Models\Song') then
    WriteLocation('PreviousStemResourcesDir',Old);
  WriteLocation('StemResourcesDir',NewPath);
#else
  Old := StemDirectory;
  if (ReadLocation('StemResourcesDir') = '') and FileExists(AddBackslash(Old) + 'Stem Engine\python.exe') then
    WriteLocation('StemResourcesDir',Old);
  WriteLocation('LastInstallDir',NewPath);
#endif
end;
