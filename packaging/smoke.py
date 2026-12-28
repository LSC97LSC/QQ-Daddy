"""Exercise the installed command-line entry point with generated, relocatable media."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile
import wave

from ace_file import save_project
from ace_writer import new_track

def run(executable, expected_version):
    with tempfile.TemporaryDirectory() as tmp:
        base=Path(tmp).resolve()
        audio=base/'弦乐 A.wav'
        with wave.open(str(audio),'wb') as w:
            w.setparams((2,2,48000,0,'NONE','')); w.writeframes(bytes(96000))
        project=json.loads((Path(__file__).resolve().parents[1]/'App/templates/ace-empty.json').read_text(encoding='utf8'))
        track=new_track('audio','Music')
        fade=dict(length=.04,shape=dict(offsetX=0.,offsetY=0.))
        track['patterns']=[dict(uuid='audio-event',name='Scene 2',path=audio.name,pos=1.,clipPos=.03,clipDur=.35,
                                dur=.5,timeUnit='sec',enabled=False,gain=-2.,fadeIn=fade,fadeOut=fade)]
        mark=new_track('marker','Cues');mark['patterns']=[dict(uuid='marker-event',name='Cut',pos=0.,clipPos=0.,dur=480.,
                                clipDur=480.,timeUnit='tick',enabled=True,color='#a03060')]
        project.update(tracks=[track],videoTracks=[],markerTracks=[mark])
        source=base/'编辑.acep';save_project(source,project)
        def request(payload, *, success=True):
            proc = subprocess.run(
                [str(executable), '--project-api', '-'],
                input=json.dumps(payload, ensure_ascii=False).encode('utf8'),
                capture_output=True, timeout=90)
            result = json.loads(proc.stdout.decode('utf8'))
            assert (proc.returncode == 0) == success, (proc.returncode, result, proc.stderr)
            return result
        def convert(src,fmt):
            receipt=base/(fmt+'.json')
            subprocess.run([str(executable),'--source',str(src),'--output',str(base),'--format',fmt,'--result-file',str(receipt)],check=True)
            return json.loads(receipt.read_text(encoding='utf8'))
        for fmt in ('cpr','npr','xml'):
            result=convert(source,fmt)
            assert result['audio_events']==1 and result['native_fades']==2 and result['range_markers']==1
            dst=Path(result.get('project') or result['xml'])
            assert dst.is_file()
            rev=convert(dst,'acep')
            from ace_file import load_project
            back,_=load_project(rev['ace_project'])
            clip=back['tracks'][0]['patterns'][0]
            assert abs(clip['pos']+clip['clipPos']-1.03)<1e-6 and not clip['enabled']
            assert back['markerTracks'][0]['patterns'][0]['color']=='#a03060'
            assert Path(clip['path']).resolve()==audio
        for fmt, field in [('cpr','project'), ('npr','project'), ('xml','xml')]:
            outbound = request(dict(op='transfer', source=str(source), format=fmt))['result']
            native = Path(outbound[field])
            assert native.is_file() and native.parent.parent == base
            if fmt == 'xml':
                guide = (native.parent / '导入说明.txt').read_text(encoding='utf8')
                assert all(item in guide for item in ('Studio One', '文件 → 打开', 'Fender Studio Pro', 'Import Files'))
            settings = dict(op='transfer', source=str(native), format='acep', output_dir=str(base/'Agent output'))
            inbound = request(settings)['result']
            converted = Path(inbound['ace_project'])
            assert converted.is_file() and converted.is_relative_to(base/'Agent output')
            back, _ = load_project(converted)
            clip = back['tracks'][0]['patterns'][0]
            assert not clip['enabled'] and Path(clip['path']).resolve() == audio
            assert abs(clip['pos'] + clip['clipPos'] - 1.03) < 1e-6
            assert abs(clip['gain'] + 2) < 0.01 and outbound['native_fades'] == 2
            assert back['markerTracks'][0]['patterns'][0]['color'] == '#a03060'
        for invalid in [dict(op='transfer',source=str(source),format='mp3'),
                        dict(op='transfer',source=str(source),format='xml',static_only='false'),
                        dict(op='transfer',source=str(source),format='xml',unknown_option=True)]:
            assert request(invalid, success=False)['error']
        help_result = subprocess.run([str(executable)], capture_output=True, timeout=10)
        assert help_result.returncode == 0 and b'--source' in help_result.stdout
        request = base / 'request.json'
        def project_request(name, payload):
            receipt = base / (name + '-api.json')
            request.write_text(json.dumps(payload), encoding='utf8')
            subprocess.run([str(executable), '--project-api', str(request),
                            '--result-file', str(receipt)], check=True)
            return json.loads(receipt.read_text(encoding='utf8'))
        conductor = base / 'Tempo.mid'
        created = project_request('tempo', dict(op='tempo_midi', destination=str(conductor),
                                  anchors=[dict(beat=0, seconds=0), dict(beat=1, seconds=0.5)]))
        assert created['version'] == expected_version and conductor.is_file()
        summary = project_request('summary', dict(op='summary', source=str(conductor)))
        assert summary['counts']['tempo'] >= 1 and len(summary['source_sha256']) == 64
        print('Both CLI entry points passed all six transfer directions, including UTF-8 JSON over stdin.')
if __name__=='__main__':
    from product_edition import FULL
    parser=argparse.ArgumentParser();parser.add_argument('executable',type=Path)
    parser.add_argument('--expected-version', default=FULL.version)
    args=parser.parse_args()
    run(args.executable, args.expected_version)

