"""Local-only smoke test. Builds synthetic clips, never starts a DAW or sends files."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import re
import struct
import subprocess
import sys
import wave

RPP = '''<REAPER_PROJECT 0.1 "7.0/x64" 0
  TEMPO 120 4 4
  SAMPLERATE 48000 0 0
  <TRACK
    NAME "T 1"
    VOLPAN 0.75 -0.25 -1 -1 1
    MUTESOLO 0 0 0
    <VOLENV2
      ACT 1 -1
      VIS 1 1 1
      ARM 0
      PT 0.4 0.6 0
    >
    <PANENV2
      ACT 1 -1
      VIS 1 1 1
      ARM 0
      PT 0.1 0.25 1
    >
    <ITEM
      POSITION 0
      LENGTH 0.37552083333333336
      LOOP 0
      NAME "T 1"
      <SOURCE MIDI
        HASDATA 1 960 QN
        E 230 bf 0b 53
        E 231 e5 21 00
        E 19 99 41 51
        E 96 e1 7f 7f
        E 144 89 41 00
        E 1 b0 7b 00
      >
    >
  >
  <TRACK
    NAME "T 2"
    VOLPAN 0.5 0.45 -1 -1 1
    MUTESOLO 1 0 0
    <ITEM
      POSITION 1.0
      LENGTH 0.5
      LOOP 0
      FADEIN 1 0.05 0 1 0 0
      FADEOUT 1 0.08 0 1 0 0
      MUTE 0 0
      VOLPAN 0.75 0 1 -1
      NAME "A & B"
      SOFFS 0.125
      <SOURCE WAVE
        FILE "Pulse.wav"
      >
    >
    <ITEM
      POSITION 2.0
      LENGTH 0.5
      LOOP 0
      FADEIN 1 0.05 0 1 0 0
      FADEOUT 1 0.08 0 1 0 0
      MUTE 0 0
      VOLPAN 0.75 0 1 -1
      NAME "A & B"
      SOFFS 0.125
      <SOURCE WAVE
        FILE "Pulse.wav"
      >
    >
  >
>
'''

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--cli',type=Path,required=True,help='Path to the matching QQ Daddy CLI')
    p.add_argument('--out',type=Path,required=True,help='New working directory')
    p.add_argument('--song-template',type=Path,help='Optional clean test .song with one music track and one mono WAV placeholder')
    a=p.parse_args()
    cli=a.cli.resolve(strict=True)
    out=a.out.resolve()
    if any(v.suffix.lower()=='.logicx' for v in (out,*out.parents)):
        p.error('Choose an independent test folder outside any project')
    if not cli.is_file() or cli.name.lower() not in ('qq daddy cli','qq daddy cli.exe'):
        p.error('Choose the trusted QQ Daddy CLI executable')
    template=a.song_template.resolve(strict=True) if a.song_template else None
    if template and (not template.is_file() or template.suffix.lower()!='.song'):
        p.error('Expected a clean host-saved .song template')
    original=digest(template) if template else None
    out.mkdir(parents=True,exist_ok=False)
    wav=out/'Pulse.wav'
    data=struct.pack('<h',1600)+bytes(3598)
    with wave.open(str(wav),'wb') as fp:
        fp.setparams((1,2,48000,0,'NONE','not compressed'))
        fp.writeframes(data*54)
    source=out/'Control.rpp'
    source.write_text(RPP,encoding='utf8')
    samples={file:digest(file) for file in (wav,source)}
    if template:samples[template]=original
    result=dict(system=platform.system(),architecture=platform.machine(),host_opened=False,
                tested='file readback only',routes=[],song_template_supplied=bool(template))
    def update():
        (out/'Feedback.json').write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
    def convert(s,target,notes=1,cc=1,bends=2,audio=2):
        stage=dict(source=s.suffix,output=target,ok=False)
        result['routes'].append(stage)
        q=dict(op='transfer',source=str(s),output_dir=str(out),format=target)
        if target=='song':q.update(song_template=str(template),song_template_sha256=original)
        try:
            proc=subprocess.run([str(cli),'--project-api','-'],input=json.dumps(q).encode(),capture_output=True,timeout=150)
            j=json.loads(proc.stdout.decode('utf-8-sig'))
            stage['exit_code']=proc.returncode
            if proc.returncode or 'error' in j:raise ValueError(str(j.get('error','CLI stopped')))
            version=j['version']
            if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+',version) or tuple(map(int,version.split('.')))<(1,5,38):
                raise ValueError('Use QQ Daddy CLI 1.5.38 or newer')
            result['version']=version
            r=j['result']
            dest=Path(r['project']).resolve(strict=True)
            if out not in dest.parents or dest in samples:raise ValueError('Unexpected destination')
            actual=[r.get(k,0) for k in ('midi_notes','midi_cc','midi_bends','audio_events')]
            if not all(type(n) is int for n in actual):raise ValueError('Bad counts')
            stage.update(notes=actual[0],cc=actual[1],bends=actual[2],audio=actual[3],
                         partial=bool(r.get('partial')),warnings=len(r.get('warnings',[])))
            if not r.get('readback_verified') or actual!=[notes,cc,bends,audio]:
                raise ValueError('Counts or readback differ')
            if target=='logicx' or s.suffix.lower()=='.logicx':
                stage['logic_events_verified']=bool(r.get('logic_midi',{}).get('readback_verified'))
                if not stage['logic_events_verified'] or stage['partial']:
                    raise ValueError('Logic event readback missing or partial')
            if target=='song' and (not r['song_audio'].get('pcm_verified') or len(list((dest.parent/'Media').glob('*.wav')))!=2):
                raise ValueError('Media check failed')
            stage['ok']=True
            return dest
        except Exception as exc:
            stage['error_class']=type(exc).__name__
            print('Local details only:',s.suffix,target,str(exc)[:450],file=sys.stderr)
        finally:
            update()
    for target in ('mid','cpr','npr','dawproject'):
        n=0 if target=='mid' else 2
        step=convert(source,target,audio=n)
        if not step:continue
        convert(step,'rpp',audio=n)
        if target=='cpr':
            logic=convert(step,'logicx')
            if logic:convert(logic,'npr')
    if template:
        step=convert(source,'song',cc=0,bends=0)
        if step:
            for fmt in ('rpp','cpr','npr','dawproject'):convert(step,fmt,cc=0,bends=0)
    result['inputs_unchanged']=all(f.is_file() and digest(f)==d for f,d in samples.items())
    result['expected_routes']=15 if template else 10
    result['file_checks_ok']=result['inputs_unchanged'] and len(result['routes'])==result['expected_routes'] and all(r['ok'] for r in result['routes'])
    update()
    print(json.dumps(result))
    return 0 if result['file_checks_ok'] else 1

if __name__=='__main__':
    sys.exit(main())
