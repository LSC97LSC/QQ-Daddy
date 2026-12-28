"""Offline QA with synthetic events and impulses. --host opts into a separate REAPER process."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import wave
from unittest.mock import patch

app=Path(__file__).resolve().parents[1]/'App'
sys.path[:0]=[str(app),str(app/'prism')]
import product_edition
import project_api
import mcp_projects


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def impulse(p):
    with wave.open(str(p),'wb') as w:
        w.setparams((1,2,48000,0,'NONE','not compressed'))
        data=bytearray(2*96000)
        for i in (12000,36000,72000):
            struct.pack_into('<h',data,i*2,8192)
        w.writeframes(data)


def fixture(p,filename):
    p.write_text(f'''<REAPER_PROJECT 0.1 "7.0/x64" 0
  TEMPO 120 4 4
  SAMPLERATE 48000 0 0
  RENDER_FILE "old.wav"
  RENDER_PATTERN "$track"
  RENDER_RANGE 1 0 90 18 1000
  RENDER_STEMS 1
  RENDER_FMT 1 1 44100
  RENDER_NORMALIZE 1 1
  <RENDER_CFG
    ZXZhdxAAAA==
  >
  <RENDER_CFG2
    bDNwbQ==
  >
  <TRACK
    NAME "test"
    VOLPAN 0.5 0 -1 -1 1
    MUTESOLO 0 0 0
    <ITEM
      POSITION 0
      LENGTH 2
      LOOP 0
      SOFFS 0
      <SOURCE WAVE
        FILE "{filename}"
      >
    >
  >
>
''',encoding='utf8')

def pattern_project(dest, only=False, broken=False, media=None):
    # Build synthetic list chunks without reading, playing or distributing original music.
    from native_create import create_from_request, _midi
    from native_document import Node, pack, string
    from native_score import geometry
    from unittest.mock import patch
    def make(seed, spec, grid, duration, name, instrument):
        node=_midi(seed,spec,grid,duration,name,instrument)
        seed.index['versions'].update(MPatternEvent=0,MDrumTrackEvent=4)
        n={'D':47,'M':8,'I':4}[name]
        node.kind={'D':'MDrumTrackEvent','M':'MMidiTrackEvent','I':'MInstrumentTrackEvent'}[name]
        node.parts[0]=geometry(0,0,48000)
        listing=node.parts[1].parts
        ordinary=bool(spec['notes'])
        listing[-2 if ordinary else -1]=pack('I',n+int(ordinary))
        for i in range(n):
            fields=[('Start',4,960.*i),('Length',4,480.),('priority',1,1),('vertical',1,0),('patternNr',1,i%4)]
            if broken and i==0:fields[1]=('Length',4,float('nan'))
            body=pack('I',len(fields))+b''.join(string(k,wide=False)+pack('Hd' if tag==4 else 'Hq',tag,v) for k,tag,v in fields)
            listing.append(Node('MPatternEvent',body))
        return node
    tracks=[dict(name=k,type='midi',notes=[dict(start=0.1,pitch=60,velocity=42,duration=.1)] if not only and k=='M' else []) for k in ('D','M','I')]
    if media:
        tracks.append(dict(type='audio',name='A',events=[dict(path=str(media),start=1,duration=.5)]))
    with patch('native_create._midi',make), patch('native_create._verify',return_value={}):
        create_from_request(dict(op='create_project',destination=str(dest),bpm=100,tracks=tracks))


def run(args):
    args.output.mkdir(exist_ok=True,parents=True)
    work=Path(tempfile.mkdtemp(prefix='qp-测试 ',dir=args.output.resolve()))
    passed,blocked=[],[]
    product_edition.current=product_edition.LITE if args.lite else product_edition.FULL
    version=product_edition.current.version
    def ask(op,fail=None,**kw):
        q=dict(op=op,**kw)
        if args.cli:
            p=subprocess.run([str(args.cli),'--project-api','-'], input=json.dumps(q).encode(),
                             capture_output=True,timeout=70)
            data=json.loads(p.stdout.decode('utf-8-sig'))
            assert ('error' in data)==bool(p.returncode)
        else:
            try:data=project_api.execute(q)
            except (ValueError,FileExistsError) as e:data=dict(error=str(e))
        assert ('error' in data)==bool(fail),(op,str(data)[:300])
        if fail:
            blocked.append(fail)
        else:
            assert data['version']==version
        return data
    def tool(name,**kw):
        if not args.cli:
            return mcp_projects.execute(name,kw)
        req=[dict(method='initialize',id=1,params=dict(protocolVersion='2025-06-18',capabilities={},clientInfo=dict(name='offline-qa',version='1'))),
             dict(method='notifications/initialized'),dict(method='tools/call',id=2,params=dict(name=name,arguments=kw))]
        buf=b''.join((json.dumps(dict(it,jsonrpc='2.0'))+'\n').encode() for it in req)
        p=subprocess.run([str(args.cli),'--daw-mcp'],input=buf,capture_output=True,timeout=70)
        hello,reply=map(json.loads,p.stdout.splitlines())
        assert hello['result']['serverInfo']['version']==version
        assert p.returncode==0 and not reply['result'].get('isError'),str(reply)[:500]
        return reply['result']['structuredContent']

    media=work/'测试 pulse.wav'
    impulse(media)
    h=sha(media)
    rpp=work/'input.rpp'
    old=work/'old.wav'
    old.write_bytes(b'leave this file alone')
    fixture(rpp,media.name)
    original=sha(rpp)
    wav=work/'master 新.wav'
    req=dict(source=str(rpp),start=.5,end=1.125,destination=str(wav),timeout_seconds=30)
    with patch.dict(os.environ,QQ_DADDY_REAPER=str(work/'not-installed/reaper.exe')):
        check=tool('reaper_render',action='check',**req)
        assert check['source_sha256']==original and check['expected_frames']==30000
        assert not check['host_found'] and not check['ready'] and not wav.exists()
        passed.append('check_without_host')
        r=dict(req,action='render',source_sha256=original,trusted=True)
        for tag,change in [('no_host',{}),('wrong_hash',dict(source_sha256='1'*64)),
                           ('missing_trust',dict(trusted=False)),('bad_rate',dict(sample_rate=0)),
                           ('unexpected_exe',dict(exe='REAPER')),('range',dict(end=.4)),
                           ('wrong_ext',dict(destination=str(work/'fake.txt')))]:
            ask('reaper.render',fail=tag,**dict(r,**change))
        assert not wav.exists()
        assert len(ask('reaper.render',**dict(req,destination=str(old)))['blocking'])>=2
        passed.append('destination_conflict')
        unlinked=work/'unlinked.rpp'
        fixture(unlinked,'absent.wav')
        check=ask('reaper.render',**dict(req,source=str(unlinked)))
        assert check['missing_media']==1 and not check['ready']
        passed.append('unlinked_media')
        damaged=work/'truncated.rpp'
        damaged.write_bytes(rpp.read_bytes()[:-4])
        ask('reaper.render',fail='truncated',source=str(damaged))
    import reaper_render
    rows,files,fx,missing,info=reaper_render.inspect_rpp(rpp.read_bytes(),work)
    scratch=work/'private'
    scratch.mkdir()
    copy=reaper_render.make_copy(rows,scratch,.5,1.125,48000).read_text('utf-8')
    assert all(key not in copy for key in ('old.wav','RENDER_CFG2','RENDER_NORMALIZE','RENDER_STEMS 1','$track'))
    assert str(media) in copy and copy.count('RENDER_FILE')==copy.count('RENDER_RANGE')==1
    passed.append('isolated_settings')
    if not args.cli:
        with patch.object(reaper_render,'executable',return_value=work/'local'/'reaper.exe'):
            def silent(exe,job,*_):
                with wave.open(str(job.parent/'mix.wav'),'wb') as w:
                    w.setparams((2,3,48000,0,'NONE','not compressed'))
                    w.writeframes(bytes(30000*6))
            with patch.object(reaper_render,'launch',silent):
                assert 'silence' in ask('reaper.render',fail='silent',**r)['error']
                assert not wav.exists()
            with patch.object(reaper_render,'launch',return_value=None):
                ask('reaper.render',fail='no_file',**r)
            with patch.object(reaper_render.subprocess,'Popen') as factory:
                proc=factory.return_value
                proc.wait.side_effect=[subprocess.TimeoutExpired('test',5),0]
                ask('reaper.render',fail='timeout',**r)
                proc.kill.assert_called_once()
            assert not wav.exists()
    native=None
    if args.host:
        with patch.dict(os.environ,QQ_DADDY_REAPER=str(args.host.resolve()),APPDATA=str(work),LOCALAPPDATA=str(work)):
            check=ask('reaper.render',**req)
            assert check['ready'] and not wav.exists()
            data=tool('reaper_render',**r)
            check=data['verification']
            assert check['file_verified'] and sha(wav)==check['sha256'] and not check['silent'] and not check['mix_approved']
            import soundfile as sf
            import numpy as np
            x,sr=sf.read(wav,always_2d=True)
            assert sr==48000 and x.shape==(30000,2),x.shape
            expected=np.zeros_like(x)
            expected[12000,:]=0.125
            assert np.array_equal(x,expected),(x.max(),x[:,0].argmax())
            native={k:check[k] for k in ('frames','encoding','channels','sample_rate','peak_dbfs','duration_error_frames','sha256')}
            native.update(impulse_index=12000,samples_exact=True)
            passed.append('host_render_24bit_master')
            ask('reaper.render',fail='existing',**r)
            assert sha(wav)==check['sha256']
    assert sha(rpp)==original and old.read_bytes()==b'leave this file alone' and sha(media)==h
    assert not list(work.glob('qd-reaper-*'))
    passed.append('source_and_old_output_unchanged')
    for ext in ('cpr','npr'):
        p=work/('events.'+ext)
        pattern_project(p,media=media)
        source=str(p)
        before=sha(p)
        q=ask('summary',source=source)
        assert q['counts']['pattern']==59 and q['counts']['note']==1 and q['counts']['audio']==1 and not q['pattern_steps_decoded']
        passed.append(ext+'_summary')
        items=tool('project_query',source=source,kind='pattern',limit=100)['items']
        assert len(items)==59 and len(set(x['id'] for x in items))==59
        assert items[1]['values']['start_tick']==960 and items[1]['values']['end_tick']==1440
        assert items[1]['values']['pattern_number_raw']==1 and not items[1]['values']['steps_decoded']
        assert abs(items[1]['seconds']-1.2)<1e-6 and not items[1]['writable']
        passed.append(ext+'_pattern_placement')
        lanes=ask('midi_parts',source=source)['tracks']
        assert [len(t['patterns']) for t in lanes]==[47,8,4]
        assert len(lanes[1]['parts'])==1 and all(not t['part_edits'] for t in lanes)
        passed.append(ext+'_mixed_lanes')
        stats=ask('diagnose_project',source=source)['source_stats']
        assert stats['status']=='partial' and stats['patterns']==stats['issues']['pattern_steps']==59
        passed.append(ext+'_aggregate_diagnostics')
        for fmt in ('mid','dawproject'):
            result=ask('transfer',source=source,format=fmt,output_dir=str(work))['result']
            assert result['patterns_skipped']==59 and result['partial'] and result['status']=='partial'
            assert result['readback_verified'] and result['midi_notes']==1
            assert sum(t['count'] for t in result['pattern_tracks'])==59
            if fmt=='dawproject':assert result['audio_events']==1
            assert 'Pattern' in (Path(result['output_directory'])/'迁徙说明.txt').read_text('utf8')
            passed.append(ext+'_'+fmt+'_partial')
        assert sha(p)==before and sha(media)==h
        for label,kw in [('only_patterns',dict(only=True)),('invalid_position',dict(broken=True))]:
            p=work/(label+'.'+ext)
            pattern_project(p,**kw)
            assert 'Pattern' in ask('transfer',fail=ext+'_'+label,source=str(p),format='mid',output_dir=str(work))['error']
    print(json.dumps(dict(version=version,edition=product_edition.current.name,passed=passed,blocked=blocked,
                          reaper_native=native,cubase16_host=False,pattern_test='synthetic placements only')))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--lite',action='store_true')
    parser.add_argument('--cli',type=Path)
    parser.add_argument('--host',type=Path,help='Explicitly opt into a REAPER run with synthetic impulses only')
    run(parser.parse_args())
