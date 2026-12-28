"""Studio One / Fender native file regression. Synthetic trigger fixtures only. No DAW or user projects."""
from pathlib import Path
import argparse
import hashlib
import json
import math
import os
import struct
import subprocess
import sys
import tempfile
import zipfile


APP=Path(__file__).resolve().parents[1]/'App'
sys.path[:0]=[str(APP),str(APP/'prism')]


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def data(p):
    with zipfile.ZipFile(p) as f:
        assert f.testzip() is None
        return {n:f.read(n) for n in f.namelist()}


def k(name):
    return b'i'+bytes([len(name)])+name.encode('ascii')


def d(x):
    return b'D'+struct.pack('>d',x)


def performance(extra=False):
    items=[]
    for i in range(2):
        items.append(b'{'+(k('start')+d(2.) if i else b'')+k('pitch')+b'i\x3c'+
                     k('noteId')+b'i'+bytes([i+1])+k('length')+d(.5)+k('velocity')+d(80/127)+
                     (k('quantize.velocity')+d(.4) if extra else b'')+b'}')
    return b'{'+k('timeFormat')+b'i\x02'+k('events')+b'['+b''.join(items)+b']'+k('envelopes')+b'[]}'


def fixture(p,layout=((0,),),mode=''):
    tracks=[]
    pool=[]
    with zipfile.ZipFile(p,'x',8) as z:
        z.comment=b'Test'
        z.writestr('metainfo.xml',b'<MetaInfo><Attribute id="Document:MimeType" value="application/x-presonus-song"/></MetaInfo>')
        for i,parts in enumerate(layout):
            clips=[]
            for j,start in enumerate(parts):
                cid=f't{i}p{j}'
                ident=cid if mode!='shared' else 't0p0'
                offset=1 if mode=='trim' else 0
                fmt=1 if mode=='units' else 2
                clips.append(f'<MusicPart length="4" name="Probe &gt; 1" clipID="{ident}" start="{start}" offset="{offset}" timeFormat="{fmt}" transpose="0"/>')
                count=2 if mode=='used' else 1
                pool.append(f'<MusicClip mediaID="{cid}" useCount="{count}"><Url url="media:///Performances/Q%20{cid}.musicx"/></MusicClip>')
                body=performance(mode=='extra')
                if mode=='invalid':body=body[:-1]
                z.writestr(f'Performances/Q {cid}.musicx',body)
            tracks.append('<MediaTrack timeFormat="2" name="Duplicate" mediaType="Music"><List x:id="Events">'+''.join(clips)+'</List></MediaTrack>')
        z.writestr('Song/mediapool.xml',('<MediaPool><Attributes x:id="rootFolder">'+''.join(pool)+'</Attributes></MediaPool>').encode())
        clock='<TempoMapSegment start="0" tempo="0.5"/>'
        if mode=='var':clock+='<TempoMapSegment start="4" tempo="0.6"/>'
        z.writestr('Song/song.xml',('<?xml version="1.0" encoding="UTF-8"?>\n<Song>'+clock+
                   '<TimeSignatureMapSegment numerator="4" denominator="4"/><List x:id="Tracks">'+''.join(tracks)+'</List></Song>').encode('utf-8-sig'))
        z.writestr('Presets/retain.bin',bytes(range(256)))
        if mode=='ambiguous':z.writestr('presets/RETAIN.bin',b'other')



def control_fixture(root,base,mode):
    """Synthetic single-change clock, mute, same-name and audio fixtures. Never ship user media."""
    import wave
    src=data(base)
    music='Devices/musictrackdevice.xml'
    audio='Devices/audiomixer.xml'
    xml=src['Song/song.xml'].decode()
    channel='<UID x:id="channelID" uid="A"/>'
    xml=xml.replace('mediaType="Music">','mediaType="Music">'+channel)
    clock=('<TempoMap x:id="tempoMap"><Attributes x:id="envelope"><EnvelopePoint value="0.28205128205128205"/>'
           '</Attributes><TempoMapSegment start="0" tempo="0.5"/></TempoMap>'
           '<TimeZoneMap x:id="timeZoneMap"><TimeZone start="0" end="316" name=""/></TimeZoneMap>')
    if mode=='stale':clock=clock.replace('0.28205128205128205','0.1')
    if mode=='points':clock=clock.replace('</Attributes>','<EnvelopePoint start="9" value="0.3"/></Attributes>')
    if mode=='custom':clock=clock.replace('end="316"','end="346"')
    xml=xml.replace('<TempoMapSegment start="0" tempo="0.5"/>',clock)
    xml=xml.replace('x:id="Tracks">','x:id="Tracks"><MarkerTrack><MarkerEvent markerType="3" timeFormat="2" start="600"/></MarkerTrack>')
    channel=('<MusicTrackChannel name="Ignore mute=&quot;1&quot;" mute="0"><UID x:id="uniqueID" uid="Chord"/></MusicTrackChannel>'
             '<MusicTrackChannel mute="0"><UID x:id="uniqueID" uid="A"/></MusicTrackChannel>')
    if mode=='duplicate':channel=channel.replace('"Chord"','"A"')
    if mode=='disagree':channel=channel.replace('mute="0"','mute="1"')
    src[music]=('<MusicTrackDevice><ChannelGroup>'+channel+'</ChannelGroup></MusicTrackDevice>').encode('utf8')
    if mode.startswith('audio'):
        wav=root/'音频 测试.wav'
        if not wav.exists():
            with wave.open(str(wav),'wb') as f:
                f.setparams((1,2,48000,0,'NONE',''))
                f.writeframes(bytes(96000))
        url=wav.as_uri()
        event=('<AudioEvent name="Test &amp; Check" start="4" length="2" timeFormat="2" speed="1" clipID="clip"/>')
        if mode=='audio-curve':event=event[:-2]+'><Attributes x:id="volumeCurve"><EnvelopePoint value="0.5"/></Attributes></AudioEvent>'
        if mode=='audio-second':event+=event.replace('start="4"','start="6"').replace('clipID="clip"','clipID="B"')
        if mode=='audio-shared':event+=event.replace('start="4"','start="8"')
        if mode=='audio-offset':event=event.replace('speed="1"','offset="1"')
        if mode=='audio-missing':url='file:///missing.wav'
        if mode=='audio-unc':url='file://test.invalid/share/never.wav'
        if mode=='audio-parent':url='../not-a-project-media.wav'
        if mode=='audio-relative':url=wav.name
        track=('<MediaTrack mediaType="Audio" name="Duplicate" timeFormat="2"><UID x:id="channelID" uid="WAV"/>'
               '<List x:id="Events">'+event+'</List></MediaTrack>')
        xml=xml.replace('</List></Song>',track+'</List></Song>')
        src[audio]=b'<AudioMixer><ChannelGroup><AudioTrackChannel mute="0"><UID x:id="uniqueID" uid="WAV"/></AudioTrackChannel></ChannelGroup></AudioMixer>'
        clip=('<AudioClip mediaID="clip" useCount="1"><Url x:id="path" url="'+url+'"/>'
              '<Attributes x:id="format" frameCount="48000" sampleRate="48000" numChannels="1"/></AudioClip>')
        if mode=='audio-short':clip=clip.replace('frameCount="48000"','frameCount="24000"')
        if mode=='audio-mismatch':clip=clip.replace('numChannels="1"','numChannels="2"')
        src['Song/mediapool.xml']=src['Song/mediapool.xml'].replace(b'</Attributes>',clip.encode()+b'</Attributes>')
    src['Song/song.xml']=xml.encode()
    dest=root/(mode+'.song')
    with zipfile.ZipFile(dest,'x',8) as f:
        for n,v in src.items():f.writestr(n,v)
    return dest


def check_controls(root,base,call,query,summary,change,convert,make,tested):
    def seed(mode):return control_fixture(root,base,mode)
    def q(p,kind,key):return next(r for r in query(p,kind) if key in r['writable'])
    def edit(p,label,changes):
        dest=root/(label+'.song')
        before=sha(p)
        report=call(change(p,dest,changes))['result']
        assert report['readback_verified'] and not report['host_open_verified'] and sha(p)==before
        return dest
    def reject(p,why,changes):
        dest=root/('reject-'+why+'.song')
        call(change(p,dest,changes),why)
        assert not dest.exists()
    def diff(a,b):
        first,second=data(a),data(b)
        return {n for n in first if second[n]!=first[n]}
    xml='Song/song.xml'
    music='Devices/musictrackdevice.xml'
    audio='Devices/audiomixer.xml'
    p=seed('fixed')
    tid=q(p,'track','muted')['id']
    cid=q(p,'tempo','bpm')['id']
    assert summary(p)['editable_mutes']==1 and summary(p)['editable_tempo']
    a=edit(p,'Muted',[(tid,'muted',False,True)])
    assert diff(p,a)=={xml,music} and data(a)[music].count(b'mute="1"')==1
    assert data(p)==data(edit(a,'Unmute',[(tid,'muted',True,False)]))
    tested.append('paired_channel_mute')
    def clock(p,bpm):
        v=q(p,'tempo','bpm')['values']
        assert abs(v['bpm']-bpm)<1e-6 and abs(v['time_zone_end_seconds']-632*60/bpm)<1e-7
        assert abs(v['tempo_envelope_value']-(bpm-10)/390)<1e-9
    a=edit(p,'Clock96',[(cid,'bpm',120,96)])
    assert diff(p,a)=={xml}
    clock(a,96)
    for bpm in (100,120,170):
        clock(edit(a,'Clock'+str(bpm),[(cid,'bpm',96,bpm)]),bpm)
    tested.append('linked_fixed_tempos')
    cpr=root/'CrossTempo.cpr'
    make(cpr,[[(0,.5,80),(2,.5,70)]],96)
    clock(Path(convert(cpr,p)['project']),96)
    tested.append('transfer_linked_tempo')
    for mode in ('custom','stale','points'):
        unsafe=seed(mode)
        reject(unsafe,mode+'_tempo',[(cid,'bpm',120,96)])
        convert(cpr,unsafe,reject=mode+'_transfer')
    for mode in ('duplicate','disagree'):
        reject(seed(mode),mode+'_uid',[(tid,'muted',False,True)])
    reject(p,'mute_numeric',[(tid,'muted',False,1)])
    reject(p,'tempo_range',[(cid,'bpm',120,405)])
    reject(p,'stale_mute',[(tid,'muted',True,False)])
    s=seed('audio-ok')
    v=q(s,'audio','fade_in_seconds')
    ev=v['id']
    at=ev.rsplit('/',1)[0]
    assert v['values']['duration_seconds']==1 and summary(s)['editable_audio_events']==1
    assert summary(s)['editable_mutes']==2 and not summary(s)['editable_tempo']
    fade=[(ev,'fade_in_seconds',0,.1),(ev,'fade_out_seconds',0,.2)]
    a=edit(s,'Fades',fade)
    assert diff(s,a)=={xml} and b'volumeCurve' in data(a)[xml]
    b=edit(a,'Short',[(at,'muted',False,True),(ev,'length_beats',2,1.5),
                      (ev,'start_beats',4,0),(ev,'fade_in_seconds',.1,0),(ev,'fade_out_seconds',.2,.15)])
    assert diff(a,b)=={xml,audio}
    v=q(b,'audio','length_beats')['values']
    assert (v['start_seconds'],v['duration_seconds'],v['fade_in_seconds'],v['fade_out_seconds'])==(0,.75,0,.15)
    tested.extend(['create_and_change_fades','move_and_shorten','audio_mute_paired'])
    for mode in ('curve','shared','short','offset'):
        reject(seed('audio-'+mode),mode+'_audio',fade)
    reject(s,'audio_tempo',[(cid,'bpm',120,96)])
    reject(s,'audio_overrun',[(ev,'length_beats',2,3)])
    reject(s,'audio_duplicate',fade+fade)
    reject(s,'audio_overlap',[(ev,'fade_in_seconds',0,.7),(ev,'fade_out_seconds',0,.6)])
    reject(seed('audio-second'),'event_overlap',[(ev,'start_beats',4,5)])
    reject(a,'fade_after_trim',[(ev,'length_beats',2,.25)])
    reject(s,'negative_start',[(ev,'start_beats',4,-1)])
    reject(s,'stale_audio',[(ev,'start_beats',3,6)])
    from native_events import read_native_events
    for dest in ('cpr','npr'):
        r=convert(b,ext=dest)
        assert r['song_audio']['migrated']==1 and not r.get('partial')
        tr,_=read_native_events(Path(r['project']))
        audio_event=next(t['events'][0] for t in tr if t['type']=='audio')
        assert audio_event['start']==0 and audio_event['duration']==.75
        assert abs(audio_event['fade_out']['length']-.15)<1e-7
        tested.append('native_wav_to_'+dest)
    assert convert(seed('audio-relative'),ext='cpr')['audio_events']==1
    tested.append('relative_media')
    for mode in ('missing','unc','parent','mismatch'):
        r=convert(seed('audio-'+mode),ext='npr')
        assert r['partial'] and not r['audio_events'] and r['song_audio']['skipped']==1
        tested.append('warn_'+mode)
    return s,ev


def main(cli,parent):
    root=Path(tempfile.mkdtemp(prefix='song-file-qa-',dir=parent))
    seed=root/'模板 Seed.song'
    fixture(seed)
    original=sha(seed)
    rejections=[]
    tested=[]
    def call(req,reject=None):
        if cli:
            args=[str(cli),'--project-api','-']
            proc=subprocess.run(args,input=json.dumps(req).encode(),capture_output=True,timeout=60)
            value=json.loads(proc.stdout.decode('utf-8-sig') or proc.stderr.decode('utf8'))
            if reject:
                assert proc.returncode!=0 and value.get('error'),value
                rejections.append(reject)
                return
            assert proc.returncode==0 and 'error' not in value,value
        else:
            from project_api import execute
            try:value=execute(req)
            except (ValueError,FileExistsError):
                if not reject:raise
                rejections.append(reject)
                return
            assert not reject,reject
        return value
    def query(p,kind='note'):
        return call(dict(op='query',kind=kind,source=str(p),limit=100))['items']
    def summary(p):
        return call(dict(op='summary',source=str(p)))
    def change(p,dest,edits):
        return dict(op='apply',source=str(p),destination=str(dest),source_sha256=sha(p),
                    changes=[dict(id=ident,parameter=key,expect=old,value=new) for ident,key,old,new in edits])
    def convert(p,template=seed,ext='song',reject=None):
        req=dict(op='transfer',source=str(p),output_dir=str(root),format=ext,presets_only=True)
        if ext=='song' and template:
            req.update(song_template=str(template),song_template_sha256=sha(template),song_source_sha256=sha(p))
        val=call(req,reject)
        if reject:return
        r=val['result']
        assert r['readback_verified'] and not r['host_open_verified'] and sha(r['project'])==r['output_sha256']
        return r
    def expect(p,rows):
        found=query(p)
        assert len(found)==len(rows),(len(found),rows)
        for row,(start,length,pitch,velocity) in zip(found,rows):
            v=row['values']
            assert v['pitch']==pitch and round(v['velocity']*127)==velocity
            assert abs(v['length']-length)<1e-5 and abs(v['content_start']-start)<1e-5,v
    def make(p,timing,bpm=120):
        tracks=[]
        for i,times in enumerate(timing):
            notes=[dict(start=b*60/bpm,duration=duration*60/bpm,pitch=65+i,velocity=vel,channel=1) for b,duration,vel in times]
            tracks.append(dict(name=f'Probe {i+1}',type='midi',notes=notes))
        call(dict(op='create_project',destination=str(p),bpm=bpm,tracks=tracks))

    assert summary(seed)['editable_parts']==1
    rid=query(seed)[0]['id']
    assert set(query(seed)[0]['writable'])=={'pitch','velocity','length','content_start'}
    assert query(seed,'clip')[0]['song_edit']['can_replace']
    out=root/'Edit.song'
    one=change(seed,out,[(rid,'pitch',60,61)])
    assert call(one)['result']['verified_changes']==1
    expect(out,[(0,.5,61,80),(2,.5,60,80)])
    s,t=data(seed),data(out)
    assert s.keys()==t.keys() and sum(a!=b for key in s for a,b in zip(s[key],t[key]))==1
    assert all(len(s[key])==len(t[key]) for key in s)
    tested.append('pitch_one_byte')
    e=root/'All four.song'
    call(change(seed,e,[(rid,'pitch',60,63),(rid,'content_start',0,.125),(rid,'length',.5,.375),(rid,'velocity',80/127,.5)]))
    expect(e,[(.125,.375,63,64),(2,.5,60,80)])
    tested.append('all_fields_implicit_zero')
    bad=root/'no.song'
    fail=dict(one,destination=str(bad))
    call(one,'existing')
    call(dict(fail,source_sha256='0'*64),'stale_hash')
    call(dict(fail,changes=one['changes']*2),'duplicate')
    for k,old,new,why in [('pitch',59,61,'stale_value'),('pitch',60,128,'pitch'),('velocity',80/127,0,'zero_velocity'),
                          ('length',.5,5,'outside'),('content_start',0,2.5,'reorder')]:
        call(change(seed,bad,[(rid,k,old,new)]),why)
    for mode in ['used','shared','invalid','trim','units','ambiguous']:
        p=root/(mode+'.song')
        fixture(p,((0,4),),mode)
        if mode!='ambiguous':assert not summary(p)['editable_parts']
        call(change(p,bad,[(rid,'pitch',60,61)]),mode)
    assert not bad.exists()
    other=root/'Extra.song'
    fixture(other,mode='extra')
    call(change(other,root/'ExtraNew.song',[(rid,'pitch',60,61)]))
    assert not query(other,'clip')[0]['song_edit']['can_replace']
    tested.append('preserve_extension')
    repl=dict(op='song.replace_notes',source=str(seed),source_sha256=original,destination=str(root/'Replaced.song'),
              parts=[dict(clip_id=rid.split('/note')[0],expect_count=2,
              notes=[dict(content_start=i/40,length=.01,pitch=60,velocity=.75) for i in range(140)])])
    assert call(repl)['result']['verified_notes']==140 and summary(repl['destination'])['counts']['note']==140
    call(dict(repl,destination=str(bad),parts=[dict(repl['parts'][0],expect_count=1)]),'stale_count')
    call(dict(repl,destination=str(bad),source=str(other),source_sha256=sha(other)),'extended_template')
    tested.append('replace_140_ids')
    midi=root/'Input.mid'
    midi.write_bytes(bytes.fromhex('4d546864000000060000000101e04d54726b0000003200ff030851442050726f626500ff510307a12000ff5804040218080090416078804100845890414881708041008740ff2f00'))
    wanted=[(0,.25,65,96),(1.5,.5,65,72)]
    cases=[]
    for source in (midi,root/'In.cpr',root/'In.npr'):
        if source!=midi:make(source,[[(0,.25,96),(1.5,.5,72)]])
        r=convert(source)
        p=Path(r['project'])
        expect(p,wanted)
        files=data(p)
        assert all(files[key]==s[key] for key in s if not key.endswith('.musicx'))
        assert not r['partial'] and r['midi_notes']==2 and r['verified_notes']==2
        cases.append(files)
        tested.append(source.suffix+'->song')
        for ext in ['cpr','npr']:
            back=convert(p,ext=ext)
            q=call(dict(op='query',kind='note',source=back['project']))
            assert [(v['start_tick']/q['ppq'],(v['end_tick']-v['start_tick'])/q['ppq'],v['pitch'],v['velocity'])
                    for v in (item['values'] for item in q['items'])]==wanted
            tested.append(source.suffix+'->song->'+ext)
    assert all(files==cases[0] for files in cases)
    cc=root/'Partial.mid'
    body=midi.read_bytes()
    cc.write_bytes(body[:18]+struct.pack('>I',len(body)-22+4)+body[22:].replace(b'\x00\x90\x41\x60',b'\x00\xb0\x01\x33\x00\x90\x41\x60'))
    res=convert(cc)
    assert res['partial'] and res['source_counts']['midi_cc']==1 and res['midi_notes']==2 and res['midi_cc']==0
    expect(res['project'],wanted)
    if not cli:
        from app import song_status
        assert song_status(res,'zh').startswith('部分完成') and 'notes only' in song_status(res,'en')
    tested.append('partial_cc')
    convert(midi,None,reject='missing_template')
    convert(midi,other,reject='extended')
    variable=root/'Var.song'
    fixture(variable,mode='var')
    convert(midi,variable,reject='variable_template')
    timed=root/'Timed.cpr'
    make(timed,[[(0,.25,90),(4,.25,88),(12,.25,86)],[(0,.25,84),(4,.25,82)]],100)
    multi=root/'Multi.song'
    fixture(multi,((0,4),(0,4)))
    multi_hash=sha(multi)
    convert(timed,seed,reject='track_count')
    result=convert(timed,multi)
    assert result['midi_tracks']==2 and len(result['extended_parts'])==1
    assert len(result['track_mapping'])==2 and result['edited_parts']==4
    expect(result['project'],[(0,.25,65,90),(0,.25,65,88),(8,.25,65,86),(0,.25,66,84),(0,.25,66,82)])
    assert abs(query(result['project'],'tempo')[0]['values']['bpm']-100)<1e-4
    tested.append('two_same_name_tracks_four_parts_tempo_length')
    multiedit=root/'multiedit.song'
    call(change(multi,multiedit,[('song/track2/clip2/note1','pitch',60,64)]))
    before,after=data(multi),data(multiedit)
    assert [n for n in before if before[n]!=after[n]]==['Performances/Q t1p1.musicx']
    assert sha(multi)==multi_hash
    tested.append('independent_edit')
    cross=root/'Cross.cpr'
    make(cross,[[(0,.5,80),(3.75,.5,81),(6,.5,82)]])
    parts=root/'Parts.song'
    fixture(parts,((0,4),))
    convert(cross,parts,reject='crossing')
    assert sha(seed)==original and not bad.exists() and not list(root.glob('.qq-song-*'))
    control,ev=check_controls(root,seed,call,query,summary,change,convert,make,tested)
    if cli:
        proc=subprocess.Popen([str(cli),'--daw-mcp'],stdin=subprocess.PIPE,stdout=subprocess.PIPE)
        seq=0
        def rpc(method,**payload):
            nonlocal seq
            seq+=1
            proc.stdin.write((json.dumps(dict(jsonrpc='2.0',id=seq,method=method,params=payload))+'\n').encode())
            proc.stdin.flush()
            return json.loads(proc.stdout.readline())['result']
        def tool(name,fail=False,**args):
            reply=rpc('tools/call',name=name,arguments=args)
            assert bool(reply.get('isError'))==fail,str(reply)[:300]
            if not fail:return reply['structuredContent']
        try:
            rpc('initialize',protocolVersion='2025-06-18')
            formats=tool('project_formats')['formats']
            assert next(x['access'] for x in formats if x['suffix']=='.song')=='mapped_copy'
            assert next(x['access'] for x in formats if x['suffix']=='.bwproject')=='read_only'
            routes=tool('transfer_formats')['routes']
            assert {k for k,r in routes.items() if 'song' in r}=={'.mid','.midi','.cpr','.npr','.rpp','.dawproject','.wav','.acep'}
            assert tool('project_summary',source=str(seed))['source_sha256']==original
            assert tool('project_query',source=str(seed),kind='note')['items'][0]['id']==rid
            a=dict(one,destination=str(root/'mcp.song'))
            a.pop('op')
            tool('project_apply_copy',**a)
            assert data(a['destination'])==t
            info=tool('transfer_inspect',source=str(midi))
            req=dict(source=str(midi),source_sha256=info['source_sha256'],format='song',song_template=str(seed),output_dir=str(root))
            tool('transfer_project',True,**req,song_template_sha256='0'*64)
            got=tool('transfer_project',**req,song_template_sha256=original)['result']
            assert data(got['project'])==cases[0]
            rejections.append('mcp_template_hash')
            tested.append('offline_mcp')
            a=change(control,root/'mcp-control.song',[(ev,'fade_in_seconds',0,.1),(ev.rsplit('/',1)[0],'muted',False,True)])
            a.pop('op')
            tool('project_apply_copy',**a)
            assert tool('project_query',source=a['destination'],kind='audio')['items'][0]['values']['fade_in_seconds']==.1
            assert any(t['values'].get('muted') for t in tool('project_query',source=a['destination'],kind='track')['items'])
            tested.append('offline_mcp_controls')
        finally:
            proc.stdin.close()
            proc.wait(timeout=20)
        plain=root/'standalone.json'
        subprocess.run([str(cli),'--source',str(midi),'--output',str(root),'--format','song','--song-template',str(seed),
                        '--result-file',str(plain)],capture_output=True,check=True,timeout=60)
        assert data(json.loads(plain.read_text('utf8'))['project'])==cases[0]
        tested.append('cli_flags')
    print(json.dumps(dict(version=summary(seed)['version'],passed=tested,rejected=rejections,
                          passed_count=len(tested),rejected_count=len(rejections),host_open_verified=False)))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--cli',type=Path)
    parser.add_argument('--lite',action='store_true')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    args.output.mkdir(exist_ok=True,parents=True)
    if args.lite:
        import product_edition
        product_edition.current=product_edition.LITE
    main(args.cli,args.output)
