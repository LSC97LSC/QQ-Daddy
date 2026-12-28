"""Offline Ableton Live Arrangement check. New synthetic files only. No DAW or network."""
import sys,os,tempfile,struct,wave,json,subprocess,hashlib,gzip,argparse
from pathlib import Path

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def fixture(wd):
    with wave.open(str(wd/'Test.wav'),'wb') as f:
        f.setparams((1,2,48000,0,'NONE',''))
        f.writeframes(struct.pack('<h',8192)*96000)
    def track(kind,no,clip):
        return f'<{kind}Track Id="{no}"><Name><UserName Value="T{no}"/><EffectiveName Value="T{no}"/></Name><DeviceChain><Mixer><Speaker><Manual Value="true"/></Speaker><Volume><Manual Value="1"/></Volume><Pan><Manual Value="0"/></Pan></Mixer><MainSequencer><ArrangerAutomation><Events><{kind}Clip Id="100" Time="0"><CurrentStart Value="0"/><CurrentEnd Value="4"/><Name Value="Test"/><Loop><LoopOn Value="false"/><LoopStart Value="0"/><LoopEnd Value="4"/><StartRelative Value="0"/></Loop><Disabled Value="false"/>{clip}</{kind}Clip></Events></ArrangerAutomation></MainSequencer></DeviceChain></{kind}Track>'
    midi=track('Midi',1,'<Notes><KeyTracks><KeyTrack Id="1"><Notes><MidiNoteEvent NoteId="1" Time="1" Duration="1" IsEnabled="true" Velocity="53"/></Notes><MidiKey Value="64"/></KeyTrack></KeyTracks><NoteIdGenerator><NextId Value="2"/></NoteIdGenerator></Notes>')
    sound=track('Audio',2,'<SampleRef><FileRef><Path Value="/missing/Test.wav"/><RelativePath Value="Test.wav"/></FileRef><DefaultSampleRate Value="48000"/><DefaultDuration Value="96000"/></SampleRef><SampleVolume Value="0.5"/><PitchCoarse Value="0"/><PitchFine Value="0"/><IsWarped Value="false"/><Fades><FadeInLength Value="0"/><FadeOutLength Value="0"/></Fades><WarpMarkers><WarpMarker BeatTime="0" SecTime="0"/><WarpMarker BeatTime="2" SecTime="0.75"/><WarpMarker BeatTime="4" SecTime="2"/></WarpMarkers>')
    text='<Ableton><LiveSet><Tracks>'+midi+sound+'</Tracks><MainTrack><DeviceChain><Mixer><Tempo><Manual Value="120"/></Tempo></Mixer></DeviceChain></MainTrack><Locators><Locators /></Locators><GroovePool><MidiClip><MidiNoteEvent NoteId="100" /></MidiClip></GroovePool></LiveSet></Ableton>'
    p=wd/'Test.als'
    p.write_bytes(gzip.compress(text.encode()))
    return p

def run(wd,cli):
    p=fixture(wd)
    fingerprint=sha(p)
    def ask(op,src=p,fail=False,**kw):
        data=dict(op=op,source=str(src),**kw)
        if not cli:
            import project_api
            try:r=project_api.execute(data)
            except ValueError:
                if fail:return
                raise
        else:
            proc=subprocess.run([cli,'--project-api','-'],input=json.dumps(data).encode(),capture_output=True,timeout=90)
            r=json.loads(proc.stdout)
            if fail and 'error' in r:return
            if proc.returncode or 'error' in r:raise ValueError(str(r)[:400])
        if fail:raise AssertionError('Guard did not reject invalid edit')
        return r
    a=ask('summary')
    assert a['counts']['note']==1 and a['excluded']['MidiNoteEvent']==1
    def rows(kind,src=p):return ask('query',src,kind=kind)['items']
    note=rows('note')[0]
    clip,ac=rows('clip')
    track=rows('track')[1]
    items=[dict(id=r['id'],parameter=k,expect=r['values'][k],value=v) for r,k,v in [
        (track,'name','T & <02>'),(track,'volume',.8),(track,'pan',-.2),(ac,'gain',.7),(ac,'fade_in',.1),(ac,'start_beats',1),(ac,'length_beats',2),(note,'Velocity',78)]]
    def dest(n):return dict(source_sha256=fingerprint,destination=str(wd/n))
    ask('apply',changes=items,**dest('Edited.als'))
    assert rows('track',wd/'Edited.als')[1]['values']['name']=='T & <02>'
    ask('apply',changes=items,fail=True,**dest('Edited.als'))
    ask('apply',changes=items,fail=True,**dict(dest('Wrong.als'),source_sha256='0'*64))
    ask('apply',changes=[dict(items[-1],expect=52)],fail=True,**dest('Wrong.als'))
    ask('als.notes',clip_id=clip['id'],edits=[dict(op='pitch',id=note['id'],note_id=1,pitch=61),dict(op='add',pitch=72,time=2,duration=.25,velocity=75)],**dest('Notes.als'))
    notes=rows('note',wd/'Notes.als')
    assert [r['values']['pitch'] for r in notes]==[61,72]
    ask('als.notes',wd/'Notes.als',clip_id=clip['id'],edits=[dict(op='delete',id=notes[1]['id'],note_id=2)],source_sha256=sha(wd/'Notes.als'),destination=str(wd/'Delete.als'))
    assert len(rows('note',wd/'Delete.als'))==1
    ask('als.markers',edits=[dict(op='add',name='Test A',time=2)],**dest('Markers.als'))
    marker=rows('marker',wd/'Markers.als')[0]
    ask('als.markers',wd/'Markers.als',edits=[dict(op='delete',id=marker['id'],name='Test A',time=2)],source_sha256=sha(wd/'Markers.als'),destination=str(wd/'NoMarkers.als'))
    assert not rows('marker',wd/'NoMarkers.als')
    preview=ask('als.preview',track=track['track'],start=0,seconds=.5,**dest('Clip.wav'))['result']
    assert preview['frames']==24000 and abs(preview['peak']-.125)<.00001 and not preview['live_host']
    x=gzip.decompress(p.read_bytes()).replace(b'IsWarped Value="false"',b'IsWarped Value="true"')
    rep=wd/'Warp.als'
    rep.write_bytes(gzip.compress(x))
    cfg=dict(output_dir=str(wd))
    r=ask('transfer',rep,format='rpp',**cfg)['result']
    assert r['midi_notes']==r['audio_events']==r['live']['resampled']==1
    out=ask('transfer',Path(r['project']),format='als',als_template=str(p),als_template_sha256=fingerprint,**cfg)['result']
    assert out['readback_verified'] and not out['host_open_verified']
    assert ask('summary',Path(out['project']))['counts']['note']==1
    assert sha(p)==fingerprint
    return dict(version=a['version'],offline=True,host_open_verified=False,edits=len(items),notes=True,markers=True,preview=preview['frames'],warped_rpp=True,template_als=True,source_unchanged=True)

if __name__=='__main__':
    a=argparse.ArgumentParser()
    a.add_argument('--cli',required=True)
    a.add_argument('--out',required=True)
    q=a.parse_args()
    if not Path(q.cli).is_file():a.error('Pass the QQ Daddy CLI path')
    root=Path(q.out).resolve()
    root.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='QQD-Live-',dir=root) as d:
        result=run(Path(d),str(Path(q.cli).resolve()))
    print(json.dumps(result,ensure_ascii=True))
