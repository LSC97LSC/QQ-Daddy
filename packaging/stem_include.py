"""Bind installer to the published stem inventory without repacking or reading any weight."""
from pathlib import Path
import json, sys, re

def generate(index,out):
    manifest=json.loads(index.read_text(encoding='utf8'))
    parts=manifest['components']
    assert manifest['schema']==1 and manifest['platform']=='windows-x64' and 0<len(parts)<100
    out.mkdir(exist_ok=True,parents=True)
    files=['Source: "{#StemIndex}"; DestDir: "{app}"; DestName: "stems.json"; Flags: ignoreversion']
    code=['var','  Needed: array[0..%d] of Boolean;'%(len(parts)-1),
          '  Scanned: Boolean;',
          'function NeedsPart(N: Integer): Boolean;','begin','  Result := Scanned and Needed[N];','end;',
          'function CheckStemFiles: String;', 'var','  I, N: Integer;', '  P, Line, Source, Missing, BaseDir: String;',
          '  Items: TArrayOfString;','begin',"  Result := ''; Missing := ''; Scanned := False;",
          "  P := ExpandConstant('{tmp}\\qqd-verify.txt');",
          "  if not FileExists(P) then ExtractTemporaryFile('qqd-verify.txt');",
          "  if not LoadStringsFromFile(P, Items) then RaiseException('Cannot open resource index');",
          '  for I := 0 to ' + str(len(parts)-1) + ' do Needed[I] := False;',
          '  BaseDir := AddBackslash(StemDirectory);', '  for I := 0 to GetArrayLength(Items)-1 do begin',
          '    Line := Items[I]; N := StrToInt(Copy(Line,1,2));',
          '    if not Needed[N] then begin',
          "      P := BaseDir + Copy(Line,67,Length(Line));",
          '      Needed[N] := not FileExists(P);',
          '      if not Needed[N] then Needed[N] := CompareText(GetSHA256OfFile(P), Copy(Line,3,64)) <> 0;',
          '      if Needed[N] then Log(P + '+"' missing or changed');",
          '    end;', '  end;']
    code += ["  Scanned := True;", "end;"]
    code += ["function HaveResources: Boolean;", "var J: Integer;", "begin", "  Result := Scanned;",
             "  for J := 0 to "+str(len(parts)-1)+" do if Needed[J] then Result := False;", "end;"]
    (out/'stem-scan.iss').write_text('\n'.join(code)+'\n',encoding='utf-8-sig')
    code = ['function CheckArchives: String;', 'var Source, Missing: String;', 'begin',
            "  ClearJoined; Missing := ''; Result := '';"]
    checks=[]
    for i,c in enumerate(parts):
        assert re.fullmatch('qqd-[a-z0-9-]+[.]zip',c['file'])
        assert re.fullmatch('[0-9a-f]{64}',c['sha256'])
        name='StemResources\\'+c['file']
        for rel,_,h in c['files']:
            assert rel.isascii() and '..' not in rel.split('/') and re.fullmatch('[0-9a-f]{64}',h)
            checks.append(f'{i:02d}'+h+rel.replace('/','\\'))
        files.append('Source: "{code:ArchivePath|'+c['file']+'}"; DestDir: "{app}"; ExternalSize: '+str(c['installedBytes'])+'; Hash: "'+c['sha256']+'"; Flags: external ignoreversion extractarchive recursesubdirs createallsubdirs uninsneveruninstall; Check: NeedsPart('+str(i)+')')
        code += [f'  if Needed[{i}] then begin',
                 "    Source := PrepareArchive('"+c['file']+"', "+str(c['bytes'])+");",
                 "    if not FileExists(Source) then Missing := Missing + #13#10 + '"+name+"'",
                 "    else if CompareText(GetSHA256OfFile(Source), '"+c['sha256']+"') <> 0 then Missing := Missing + #13#10 + '"+name+"';",
                 '  end;']
    code += ["  if Missing <> '' then Result := CustomMessage('MissingParts') + Missing",
             "  else Log('Required resource packages checked');",'end;']
    (out/'qqd-verify.txt').write_text('\n'.join(checks)+'\n',encoding='ascii')
    (out/'stem-code.iss').write_text('\n'.join(code)+'\n',encoding='utf-8-sig')
    (out/'stem-files.iss').write_text('\n'.join(files)+'\n',encoding='utf-8-sig')
if __name__=='__main__':generate(*map(Path,sys.argv[1:]))
