"""Build new project files from a timeline measured in seconds."""
from pathlib import Path
import struct,zipfile,zlib,json
import xml.etree.ElementTree as E
from native_events import need
from product_edition import current


def events(notes,bpm,cc=(),bends=()):
    out=[]
    scale=bpm*960/60
    for n in notes:
        a=round(n['start']*scale)
        b=max(a+1,round((n['start']+n['duration'])*scale))
        ch=n.get('channel',1)-1
        out.extend([(a,144+ch,n['pitch'],n['velocity']),(b,128+ch,n['pitch'],0)])
    for b in bends:
        out.append((round(b['start']*scale),223+b['channel'],b['value']&127,b['value']>>7))
    if not cc and not bends:return sorted(out)
    for c in cc:
        out.append((round(c['start']*scale),175+c['channel'],c['controller'],c['value']))
    return sorted(out,key=lambda x:(x[0],{128:0,176:1,224:1,144:2}[x[1]&240]))

def midi(dest,tracks,bpm):
    from parameter_midi import packed
    def chunk(data):
        data+=b'\0\xff\x2f\0'
        return b'MTrk'+struct.pack('>I',len(data))+data
    with dest.open('xb') as f:
        f.write(b'MThd'+struct.pack('>IHHH',6,1,len(tracks)+1,960))
        f.write(chunk(b'\0\xff\x51\3'+round(60000000/bpm).to_bytes(3,'big')))
        for t in tracks:
            name=t['name'].encode()
            buf=bytearray(b'\0\xff\3'+packed(len(name))+name)
            prev=0
            for tick,tag,key,v in events(t['notes'],bpm,t.get('cc',()),t.get('bends',())):
                buf+=packed(tick-prev)+bytes([tag,key,v])
                prev=tick
            f.write(chunk(buf))

def ace(dest,tracks,bpm,ptx=None):
    from ace_file import save_project
    from ace_writer import new_track,new_id
    d=json.loads((Path(__file__).parent/'templates/ace-empty.json').read_text('utf8'))
    d['tempos'][0]['bpm']=bpm
    d.update(tracks=[],videoTracks=[],markerTracks=[],minBpm=min(bpm,60.),maxBpm=max(bpm,180.))
    longest=0
    def clip(name):
        fade=dict(length=0.,shape=dict(offsetX=0.,offsetY=0.))
        return dict(name=name,enabled=True,color='',uuid=new_id(),fadeIn=fade,fadeOut=dict(fade,crossfade=False),extraInfo={})
    for t in tracks:
        tr=new_track(t['type'],t['name'])
        if ptx:tr.update(gain=t['gain'],pan=t['pan'],mute=t['mute'])
        d['tracks'].append(tr)
        if t['type']=='midi':
            ns=[dict(pos=round(n['start']*8*bpm),dur=max(1,round(n['duration']*8*bpm)),pitch=n['pitch'],
                  velocity=n['velocity'],uuid=new_id(),lyric='',extraInfo={}) for n in t['notes']]
            dur=max(n['pos']+n['dur'] for n in ns)
            tr['patterns'].append(dict(clip(t['name']),pos=0,clipPos=0,dur=dur,clipDur=dur,notes=ns,timeUnit='tick'))
            longest=max(longest,dur)
        else:
            import soundfile as sf
            for a in t['events']:
                tr['patterns'].append(dict(clip(a['name']),path=Path(a['path']).as_posix(),pos=a['start']-a['offset'],
                      clipPos=a['offset'],clipDur=a['duration'],dur=sf.info(a['path']).duration,timeUnit='sec',gain=0.,isStreaming=False))
                if ptx:
                    c=tr['patterns'][-1]
                    c['gain']=a['gain']
                    c['fadeIn']['length']=a['fade_in']
                    c['fadeOut']['length']=a['fade_out']
                longest=max(longest,round((a['start']+a['duration'])*bpm*8))
    d['duration']=max(d['duration'],longest+1920)
    if ptx:
        from ptx_ace import add_markers,verify
        add_markers(d,ptx,bpm)
    save_project(dest,d)
    if ptx:verify(dest,tracks,ptx,bpm)

def exchange(dest,tracks,bpm):
    import soundfile as sf
    node=E.SubElement
    root=E.Element('Project',version='1.0')
    node(root,'Application',name=current.name,version=current.version)
    tr=node(root,'Transport')
    node(tr,'Tempo',value=str(bpm),unit='bpm',id='tempo')
    node(tr,'TimeSignature',numerator='4',denominator='4',id='meter')
    structure=node(root,'Structure')
    lanes=node(node(root,'Arrangement',id='arrangement'),'Lanes',timeUnit='beats')
    media={}
    beat=lambda v:format(v*bpm/60,'.12g')
    for i,t in enumerate(tracks):
        tid='track'+str(i)
        typ='notes' if t['type']=='midi' else 'audio'
        track=node(structure,'Track',id=tid,contentType=typ,name=t['name'])
        channel=node(track,'Channel',id='channel'+str(i),role='regular',audioChannels='2',destination='master')
        if 'exchange_volume' in t:
            node(channel,'Pan',id='pan'+str(i),unit='normalized',value=str(t['exchange_pan']),min='0',max='1')
            node(channel,'Volume',id='volume'+str(i),unit='linear',value=str(t['exchange_volume']),min='0',max=str(max(2,t['exchange_volume'])))
        if 'muted' in t:node(channel,'Mute',id='mute'+str(i),value=str(t['muted']).lower())
        clips_parent=node(lanes,'Lanes',track=tid)
        if t.get('bends') or t.get('automation'):
            from rpp_transfer import emit as emit_extra
            emit_extra(clips_parent,t,beat,i)
        clips=node(clips_parent,'Clips',timeUnit='beats')
        if typ=='notes':
            end=max((n['start']+n['duration'] for n in t['notes']),default=0.)
            if t.get('bends'):end=max(end,max(x['start'] for x in t['bends'])+.001)
            if t.get('cc'):
                from migration_cc import emit
                emit(clips_parent,t,beat)
                end=max(end,t['cc'][-1]['start']+.001)
            notes=node(node(clips,'Clip',time='0',duration=beat(end),name=t['name'],contentTimeUnit='beats'),'Notes')
            for n in t['notes']:
                node(notes,'Note',channel=str(n.get('channel',1)-1),key=str(n['pitch']),time=beat(n['start']),duration=beat(n['duration']),vel=str(n['velocity']/127))
        else:
            for a in t['events']:
                path=a['path']
                info=sf.info(path)
                name=media.setdefault(path,'Audio/source-%04d.wav'%(len(media)+1))
                dur=beat(a['duration'])
                c=node(clips,'Clip',name=a['name'],time=beat(a['start']),duration=dur,contentTimeUnit='beats',playStart='0')
                if 'exchange_volume' in t:
                    c.attrib.update(fadeTimeUnit='seconds',fadeInTime=str(a['fade_in']),fadeOutTime=str(a['fade_out']))
                if a.get('enabled') is False:c.set('enabled','false')
                warp=node(c,'Warps',timeUnit='beats',contentTimeUnit='seconds')
                audio=node(warp,'Audio',duration=str(info.duration),sampleRate=str(info.samplerate),channels=str(info.channels),algorithm='raw')
                node(audio,'File',path=name,external='false')
                node(warp,'Warp',time='0',contentTime=str(a['offset']))
                node(warp,'Warp',time=dur,contentTime=str(a['offset']+a['duration']))
    master=node(structure,'Track',id='out',name='Master',contentType='audio')
    node(master,'Channel',id='master',role='master',audioChannels='2')
    with zipfile.ZipFile(dest,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=1) as z:
        z.writestr('project.xml',E.tostring(root,encoding='utf-8',xml_declaration=True))
        z.writestr('metadata.xml',b'<?xml version="1.0" encoding="UTF-8"?><MetaData/>')
        for path,name in media.items():z.write(path,name)

def rpp(dest,tracks,bpm):
    def q(s):
        for quote in ('"',chr(39),chr(96)):
            if quote not in s:return quote+s+quote
        return '"'+s.replace('"',"'")+'"'
    lines=['<REAPER_PROJECT 0.1 "7.0/x64" 0',f'  TEMPO {bpm} 4 4','  SAMPLERATE 48000 0 0']
    for t in tracks:
        lines.extend(['  <TRACK','    NAME '+q(t['name'])])
        if 'volume' in t:
            lines.extend([f"    VOLPAN {t['volume']} {t['pan']} -1 -1 1",f"    MUTESOLO {int(t['muted'])} 0 0"])
            for lane,tag in [('volume','VOLENV2'),('pan','PANENV2')]:
                pts=[p for p in t.get('automation',()) if p['lane']==lane]
                if not pts:continue
                lines.extend(['    <'+tag,'      ACT 1 -1','      VIS 1 1 1','      ARM 0'])
                for pt in sorted(pts,key=lambda p:p['seconds']):
                    lines.append(f"      PT {pt['seconds']} {pt['value']} {pt['shape']}")
                lines.append('    >')
        if t['type']=='midi':
            points=events(t['notes'],bpm,t.get('cc',()),t.get('bends',()))
            length=(points[-1][0]+1)*60/(bpm*960)
            lines.extend(['    <ITEM','      POSITION 0',f'      LENGTH {length}','      LOOP 0','      NAME '+q(t['name']),
                          '      <SOURCE MIDI','        HASDATA 1 960 QN'])
            prev=0
            for tick,tag,key,vel in points:
                lines.append(f'        E {tick-prev} {tag:02x} {key:02x} {vel:02x}')
                prev=tick
            lines.extend(['        E 1 b0 7b 00','      >','    >'])
        for a in t.get('events',[]):
            need(not any(v in a['path'] for v in ('\n','\r','"')),'Unsupported audio filename')
            lines.extend(['    <ITEM','      POSITION '+str(a['start']),'      LENGTH '+str(a['duration']),'      LOOP 0',
                          f"      FADEIN 1 {a.get('fade_in',0)} 0 1 0 0",f"      FADEOUT 1 {a.get('fade_out',0)} 0 1 0 0",
                          f"      MUTE {int(not a.get('enabled',True))} 0",f"      VOLPAN {a.get('item_gain',1)} 0 1 -1",
                          '      NAME '+q(a['name']),'      SOFFS '+str(a['offset']),'      <SOURCE WAVE',
                          '        FILE '+q(a['path']),'      >','    >'])
        lines.append('  >')
    lines.append('>')
    dest.write_text('\n'.join(lines)+'\n',encoding='utf8')

def lmms(dest,tracks,bpm):
    root=E.Element('lmms-project',type='song',version='1.0',creator='LMMS',creatorversion='1.2.2')
    node=E.SubElement
    node(root,'head',bpm=str(bpm),timesig_numerator='4',timesig_denominator='4',mastervol='100',masterpitch='0')
    container=node(node(root,'song'),'trackcontainer',type='song')
    for t in tracks:
        track=node(container,'track',type='0',name=t['name'],muted='0',solo='0')
        inst=node(track,'instrumenttrack',vol='100',pan='0',pitch='0',basenote='57')
        node(node(inst,'instrument',name='tripleoscillator'),'tripleoscillator')
        patt=node(track,'pattern',type='1',name=t['name'],pos='0',muted='0')
        for n in t['notes']:
            node(patt,'note',pos=str(round(n['start']*bpm*.8)),key=str(n['pitch']-12),
                 len=str(max(1,round(n['duration']*bpm*.8))),vol=str(max(1,round(n['velocity']/1.27))),pan='0')
    data=E.tostring(root,encoding='utf-8',xml_declaration=True)
    dest.write_bytes(data if dest.suffix=='.mmp' else struct.pack('>I',len(data))+zlib.compress(data))
