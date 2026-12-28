var
  WorkDir: String;
  Joined: TArrayOfString;

procedure ClearJoined;
var I: Integer;
begin
  if WorkDir <> '' then begin
    for I := 0 to GetArrayLength(Joined)-1 do
      if Joined[I] <> '' then DeleteFile(Joined[I]);
    RemoveDir(WorkDir);
    WorkDir := '';
  end;
  SetArrayLength(Joined,0);
end;

function ArchivePath(Name: String): String;
begin
  Result := ExpandConstant('{src}\StemResources\') + Name;
  if (WorkDir <> '') and FileExists(AddBackslash(WorkDir) + Name) then
    Result := AddBackslash(WorkDir) + Name;
end;

function PrepareArchive(Name: String; Expected: Int64): String;
var
  Input, Output: TFileStream;
  Part, Path, Root, Temp: String;
  I, N: Integer;
  A, B: Int64;
begin
  Path := ExpandConstant('{src}\StemResources\') + Name;
  Result := Path;
  if FileExists(Path) then Exit;
  if not FileSize64(Path+'.001', A) or not FileSize64(Path+'.002', B) then Exit;
  if (A <= 0) or (B <= 0) or (A+B <> Expected) then Exit;
  if WorkDir = '' then begin
    Root := AddBackslash(WizardDirValue);
    if not ForceDirectories(WizardDirValue) then RaiseException(CustomMessage('CannotPrepare'));
    Temp := Root + '.QQDaddy-Resources-' + IntToStr(Random(1000000000));
    if not CreateDir(Temp) then RaiseException(CustomMessage('CannotPrepare'));
    WorkDir := Temp;
  end;
  Result := AddBackslash(WorkDir) + Name;
  N := GetArrayLength(Joined);
  SetArrayLength(Joined,N+1);
  Joined[N] := Result;
  Output := TFileStream.Create(Result, fmCreate);
  try
    for I := 1 to 2 do begin
      Part := Path + '.00' + IntToStr(I);
      Input := TFileStream.Create(Part, fmOpenRead or fmShareDenyWrite);
      try
        Output.CopyFrom(Input,0,1048576);
      finally
        Input.Free;
      end;
    end;
  finally
    Output.Free;
  end;
end;

procedure DeinitializeSetup;
begin
  ClearJoined;
end;
