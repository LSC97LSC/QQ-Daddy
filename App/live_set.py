"""Scoped Ableton Live Set access. Edit only mapped nodes, preserve all other XML bytes."""
import gzip, hashlib, math, os, re, tempfile
from pathlib import Path
from collections import Counter, defaultdict
from xml.parsers import expat
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape
from parameter_model import Index, Row, number
from portable_projects import ALS_TRACKS, TEXT, BOOL, FLOAT, DURATION, KEY, convert, iter_attrs, read_document
from native_events import need

def value(node,key,default=''):
    e=node.find(key) if node is not None else None
    return e.get('Value',default) if e is not None else default

def num(node,key,default=0.):
    v=float(value(node,key,default))
    need(math.isfinite(v),'Invalid Live value')
    return v

def flag(node,key):
    return value(node,key,'false') in ('true','1')

def safe_text(s):
    return escape(s,{'"':'&quot;',"'":'&apos;'}).encode()

def encode(v):
    if type(v)==bool:return b'true' if v else b'false'
    if type(v)==str:return safe_text(convert(v,TEXT,True))
    return str(v).encode()

def tree(doc):
    # XML comments, plugin state and the other 90% of a Set are never reserialized.
    need(not doc.startswith((b'\xff\xfe',b'\xfe\xff')) and not b'\0' in doc[:128],'Expected UTF-8 ALS')
    parser=expat.ParserCreate()
    spans={}
    stack=[]
    seq=0
    root=[]
    skipped=Counter()
    def reject(*args):raise ValueError('Unsupported Live XML declaration')
    parser.StartDoctypeDeclHandler=parser.ExternalEntityRefHandler=parser.EntityDeclHandler=reject
    parser.XmlDeclHandler=lambda v,e,s: reject() if e and e.lower().replace('-','') not in ('utf8','usascii') else None
    def start(tag,attrs):
        nonlocal seq
        seq+=1
        need(seq<=3500000 and len(stack)<240,'Live XML is too complex')
        parent=stack[-1] if stack else None
        if not stack:need(tag=='Ableton','Expected an Ableton Live Set')
        elif parent is None:
            if tag in ('MidiNoteEvent','MidiClip','AudioClip'):skipped[tag]+=1
            stack.append(None)
            return
        elif (tag in ('GroovePool','Devices','DeviceChainWithEmptyLanes','FreezeSequencer','ClipSlotList','TakeLanes','PluginDevice','BrowserContent','Onsets','AutomationLanes','Scene') or
              (parent.tag=='LiveSet' and tag not in ('Tracks','MainTrack','MasterTrack','Locators','NextPointeeId')) or
              (tag in ('MidiClip','AudioClip') and (len(stack)<2 or parent.tag!='Events' or stack[-2].tag!='ArrangerAutomation'))):
            if tag in ('MidiClip','AudioClip'):skipped[tag]+=1
            stack.append(None)
            return
        node=ET.Element(tag,attrs)
        if parent is not None:parent.append(node)
        else:root.append(node)
        stack.append(node)
        spans[node]=[parser.CurrentByteIndex,None,seq]
    def end(tag):
        node=stack.pop()
        if node is None:return
        pos=parser.CurrentByteIndex
        if doc[pos:pos+2]==b'</' and (doc[pos-2:pos]!=b'/>' or doc.find(b'>',spans[node][0],pos)!=pos-1):pos=doc.index(b'>',pos)+1
        spans[node][1]=pos
    parser.StartElementHandler=start
    parser.EndElementHandler=end
    parser.Parse(doc,True)
    need(len(root)==1 and len(root[0].findall('LiveSet'))==1,'Expected one LiveSet')
    return root[0].find('LiveSet'),spans,skipped

def changed(doc,edits):
    result=bytearray()
    prev=0
    for start,end,data in sorted(edits,key=lambda e:e[:2]):
        need(prev<=start<=end<=len(doc),'Overlapping ALS changes')
        result.extend(memoryview(doc)[prev:start]);result.extend(data);prev=end
    result.extend(memoryview(doc)[prev:])
    return bytes(result)

def tempo_param(t):
    return t.find('DeviceChain/Mixer/Tempo')

def automation(track,param):
    if param is None:return []
    target=param.find('AutomationTarget')
    if target is None or not target.get('Id'):return []
    return [env for env in track.findall('AutomationEnvelopes/Envelopes/AutomationEnvelope')
            if value(env,'EnvelopeTarget/PointeeId')==target.get('Id')]

def load(path):
    with path.open('rb')as f:
        raw=f.read(256*1024*1024+1)
    need(len(raw)<=256*1024*1024,'Compressed Set too large')
    import io
    return Live(read_document(io.BytesIO(raw),'.als')),hashlib.sha256(raw).hexdigest()

class Live(Index):
    def __init__(self,doc):
        super().__init__()
        self.doc=doc
        self.root,self.span,self.excluded=tree(doc)
        self.byrow={}
        self.tracks={}
        self.clips={}
        self.parents={}
        self.main=None
        self.envelopes={}
        self.markers=[]
        self.scopes=Counter()
        tracks=list(self.root.findall('Tracks/*'))+list(self.root.findall('MainTrack'))+list(self.root.findall('MasterTrack'))
        for t in tracks:
            if t.tag not in ALS_TRACKS:continue
            tid=t.tag+'-'+t.get('Id',str(self.span[t][2]))
            need(tid not in self.tracks,'Duplicate Live track ID')
            self.tracks[tid]=t
            if t.tag in ('MasterTrack','MainTrack'):self.main=t
            self.index_track(t,tid)
        self.locators=self.root.find('Locators/Locators')
        for node in self.root.findall('Locators/Locators/Locator'):
            r=self.row(node,'','marker',node.find('Name'))
            self.field(r,'Value',node,'Name',TEXT)
            self.field(r,'time',node,'Time',DURATION)
            r.values['song_start']=flag(node,'IsSongStart')
            if r.values['song_start']:r.setters.pop('time',None)
            self.markers.append(r)
    def row(self,node,tid,kind,anchor=None,**data):
        ref=node if anchor is None else anchor
        r=self.add(Row('node/'+str(self.span[ref][2]),tid,kind,data))
        self.byrow[r.id]=node
        return r
    def field(self,r,key,node,path,rule,attr='Value',writable=True):
        e=node.find(path) if path else node
        if e is None or attr not in e.attrib:return
        try:v=convert(e.get(attr),rule)
        except (KeyError,ValueError,OverflowError):
            self.gaps.append(dict(id=r.id,reason='Unmapped '+key))
            return
        r.values[key]=v
        if writable:r.setters[key]=(e,attr,rule)
    def index_track(self,t,tid):
        name=value(t,'Name/EffectiveName') or value(t,'Name/UserName')
        r=self.row(t,tid,'track',type=t.tag,name=name,group=value(t,'TrackGroupId','-1'))
        user=t.find('Name/UserName')
        if user is not None and t.find('Name/EffectiveName') is not None:r.setters['name']=(user,'Value',TEXT)
        e=t.find('Name/EffectiveName')
        if e is not None:self.row(e,tid,'track_name',name=name)
        props={'volume':('Volume',('float',0,1.9952624)),'pan':('Pan',('float',-1,1)),'enabled':('Speaker',BOOL),
               'bpm':('Tempo',('float',20,999)),'meter':('TimeSignature',('int',0,494))}
        for k,(param,rule) in props.items():
            node=t.find('DeviceChain/Mixer/'+param)
            if node is None:continue
            env=automation(t,node)
            points=[e for a in env for e in a.findall('Automation/Events/*') if e.tag in ('FloatEvent','EnumEvent','BoolEvent')]
            self.envelopes[tid,k]=points
            isauto=len(points)>1 or any(float(e.get('Time',-1))>=0 for e in points)
            if isauto:r.values.setdefault('automated',[]).append(k)
            if k=='pan' and value(t,'DeviceChain/Mixer/PanMode','0')!='0':isauto=True
            self.field(r,k,node,'Manual',rule,writable=not isauto and k!='meter')
            for pt in points:
                when=float(pt.get('Time',-1))
                if when<0:continue
                a=self.row(pt,tid,'tempo' if k=='bpm' else 'automation',lane=k,beat=when)
                self.field(a,'value',pt,None,rule,writable=False)
        for seq in t.findall('.//ArrangerAutomation/Events'):
            for c in seq:
                if c.tag not in ('MidiClip','AudioClip'):continue
                if t.tag not in ('AudioTrack','MidiTrack'):continue
                self.index_clip(c,tid)
    def index_clip(self,c,tid):
        midi=c.tag=='MidiClip'
        start=num(c,'CurrentStart',c.get('Time',0))
        end=num(c,'CurrentEnd',start+4)
        r=self.row(c,tid,'clip',c.find('Name'),type=c.tag,start_beats=start,length_beats=end-start,
                   loop=flag(c,'Loop/LoopOn'),scope='arrangement')
        self.clips[r.id]=r
        self.scopes[c.tag]+=1
        self.field(r,'Value',c,'Name',TEXT)
        self.field(r,'disabled',c,'Disabled',BOOL)
        if end>start>=0 and c.find('CurrentEnd') is not None and abs(float(c.get('Time',start))-start)<1e-7:
            if c.find('CurrentStart') is not None or 'Time' in c.attrib:r.setters['start_beats']=(c,'Time',DURATION)
            r.setters['length_beats']=(c.find('CurrentEnd'),'Value',DURATION)
        if not midi:
            r.values.update(warped=flag(c,'IsWarped'),warp_markers=len(c.findall('WarpMarkers/WarpMarker')),
                            path=value(c,'SampleRef/FileRef/Path') or value(c,'SampleRef/FileRef/RelativePath'),
                            relative_path=value(c,'SampleRef/FileRef/RelativePath'))
            for k,p,rule in [('gain','SampleVolume',('float',0,16)),('pitch','PitchCoarse',('int',-48,48)),
                 ('cents','PitchFine',('int',-50,50)),('fade_in','Fades/FadeInLength',DURATION),
                 ('fade_out','Fades/FadeOutLength',DURATION),('offset','Loop/LoopStart',FLOAT)]:
                self.field(r,k,c,p,rule,writable=not (k=='offset' and r.values['loop']))
            r.values['offset_unit']='beats' if r.values['warped'] else 'seconds'
            if c.find('SampleRef/FileRef/Path') is not None and c.find('SampleRef/FileRef/RelativePath') is not None:
                r.setters['path']=(c,'path',TEXT)
        else:
            for lane in c.findall('Notes/KeyTracks/KeyTrack'):
                lid=str(self.span[lane][2])
                key=int(value(lane,'MidiKey',-1))
                for n in lane.findall('Notes/MidiNoteEvent'):
                    a=self.row(n,tid,'note',clip_id=r.id,key_lane=lid,pitch=key,note_id=n.get('NoteId'))
                    self.parents[a.id]=r.id
                    for k,v in [('Time',FLOAT),('Duration',DURATION),('Velocity',('float',1,127)),('OffVelocity',('float',0,127)),('IsEnabled',BOOL)]:
                        self.field(a,k,n,None,v,k)
                keynode=lane.find('MidiKey')
                if keynode is not None:self.row(keynode,tid,'key_lane',key_lane=lid,pitch=key,clip_id=r.id)
    def raw(self,node):
        a,b,_=self.span[node]
        return self.doc[a:b]
    def put(self,edits,node,key,v):
        need(node is not None,'Missing field in Live Set')
        for m in iter_attrs(self.doc,self.span[node][0]+1+len(node.tag)):
            if m[1].decode()==key:
                edits.append((*m.span(3),encode(v)))
                return
        raise ValueError('Missing Live attribute '+key)
    def setval(self,edits,c,path,v,optional=False):
        field=c.find(path)
        if optional and field is None:return
        self.put(edits,field,'Value',v)
    def replace(self,edits,c,data):
        edits.append((*self.span[c][:2],data))
    def insert(self,edits,node,raw):
        need(node is not None,'Missing Live container')
        a,b,_=self.span[node]
        if self.doc[b-2:b]==b'/>':
            edits.append((b-2,b,b'>'+raw+b'</'+node.tag.encode()+b'>'))
        else:
            end=self.doc.rfind(b'</',a,b)
            need(end>=a,'Invalid Live container')
            edits.append((end,end,raw))
    def timing(self,edits,c,start,length):
        need(0<=start<=1e9 and 0<length<=1e8,'Invalid clip start or length')
        if 'Time' in c.attrib:self.put(edits,c,'Time',start)
        self.setval(edits,c,'CurrentStart',start,True)
        self.setval(edits,c,'CurrentEnd',start+length)
    def change(self,q,dest):
        from project_api import matches
        changes=q.get('changes')
        need(isinstance(changes,list) and 1<=len(changes)<=2048,'Use 1..2048 ALS changes')
        wanted={}
        edits=[]
        groups=defaultdict(dict)
        for ch in changes:
            rid,k=ch['id'],ch['parameter']
            r=self.rows.get(rid)
            need(r is not None and matches(r,q,self.ppq) and q.get('parameter','').casefold() in k.casefold(),'Invalid edit filter or ID')
            need((rid,k) not in wanted and k in r.setters,'Unsupported or repeated ALS parameter '+k)
            need(ch['expect']==r.values[k] and isinstance(ch['expect'],bool)==isinstance(r.values[k],bool),'Original value changed')
            node,attr,rule=r.setters[k]
            v=convert(ch['value'],rule,True)
            wanted[rid,k]=v
            groups[rid][k]=v
            origin=self.byrow[rid]
            if k in ('start_beats','length_beats'):continue
            if k=='path':
                from live_transfer import relink
                relink(self,edits,origin,v,dest)
                continue
            if k=='Duration':need(v>0,'Use a positive note duration')
            if k=='name':
                need(v.strip() and len(v)<=255,'Choose a nonblank track name')
                self.setval(edits,origin,'Name/EffectiveName',v)
            if k=='enabled' or k in ('volume','pan','bpm'):
                pts=self.envelopes[r.track,k]
                if len(pts)==1 and float(pts[0].get('Time'))<0:self.put(edits,pts[0],'Value',v)
            self.put(edits,node,attr,v)
        for rid,fields in groups.items():
            row=self.rows[rid]
            if row.kind!='clip':continue
            vals=dict(row.values,**fields)
            node=self.byrow[rid]
            if 'start_beats' in fields or 'length_beats' in fields:
                self.timing(edits,node,vals['start_beats'],vals['length_beats'])
                if 'length_beats' in fields and not vals['loop'] and (vals.get('warped') or node.tag=='MidiClip'):
                    stop=vals.get('offset',num(node,'Loop/LoopStart'))+num(node,'Loop/StartRelative')+vals['length_beats']
                    self.setval(edits,node,'Loop/LoopEnd',stop,True)
            if 'fade_in' in fields or 'fade_out' in fields or 'length_beats' in fields:
                need(vals.get('fade_in',0)+vals.get('fade_out',0)<=vals['length_beats']+1e-7,'Fades exceed clip length')
            if any(k in fields for k in ('offset','length_beats','start_beats')) and node.tag=='AudioClip':
                from live_transfer import check_range
                check_range(self,edits,node)
        def verify(back):
            need(back.rows.keys()==self.rows.keys(),'ALS objects changed')
            for (rid,k),v in wanted.items():
                need(back.rows[rid].values.get(k)==v or (k=='length_beats' and abs(back.rows[rid].values[k]-v)<1e-7),'Live readback mismatch '+k)
        return edits,verify,dict(verified_changes=len(changes))

def publish(p,sha,dest,live,edits,verify):
    need(edits and not dest.exists() and not dest.is_symlink() and dest.suffix.lower()=='.als','Choose a new .als file')
    new=changed(live.doc,edits)
    need(len(new)<=256*1024*1024,'Output Live Set too large')
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent,prefix='.qd-live-',delete=False)as f:
        tmp=Path(f.name)
    try:
        with gzip.open(tmp,'wb',compresslevel=5)as z:z.write(new)
        back,d=load(tmp)
        need(back.doc==new,'Live Set readback changed XML')
        verify(back)
        from convert_project import sha as hashfile
        need(hashfile(p)==sha,'Live Set changed during operation')
        os.link(tmp,dest)
        return d
    finally:tmp.unlink(missing_ok=True)

def execute(p,q,version):
    from project_api import records,page
    op=q['op']
    need(p.suffix.lower()=='.als' and p.is_file() and not p.is_symlink(),'Expected local .als file')
    allowed={'summary':set(),'gaps':{'offset','limit'},'query':{'offset','limit','kind','id','track','parameter'},
             'apply':{'changes','kind','id','track','parameter'},'als.notes':{'clip_id','edits'},'als.markers':{'edits'},
             'als.preview':{'track','start','seconds','sample_rate'}}
    need(op in allowed and not q.keys()-allowed[op]-{'op','source','source_sha256','destination'},'Unknown ALS option')
    idx,sha=load(p)
    base=dict(version=version,format='Ableton Live',source_sha256=sha)
    if op=='summary':return dict(base,counts=dict(Counter(r.kind for r in idx.rows.values())),arrangement=dict(idx.scopes),excluded=dict(idx.excluded),scope='arrangement_only',host_open_verified=False)
    if op=='query':return dict(base,**page(records(idx,q),q))
    if op=='gaps':
        gaps=idx.gaps+[dict(reason='Arrangement only. Groove Pool, Session and take lanes excluded.',excluded=dict(idx.excluded))]
        return dict(base,**page(gaps,q))
    if op=='als.preview':
        need(q.get('source_sha256')==sha,'Repeat summary')
        from live_transfer import preview
        return dict(base,result=preview(idx,p,sha,q))
    need(q.get('source_sha256')==sha,'Read summary again. The Live Set changed or no fingerprint was supplied.')
    dest=Path(q['destination']).absolute()
    if op=='apply':edits,verify,stats=idx.change(q,dest)
    else:
        from live_events import edit
        edits,verify,stats=edit(idx,q)
    digest=publish(p,sha,dest,idx,edits,verify)
    return dict(base,result=dict(destination=str(dest),output_sha256=digest,relative_media_base_changed=p.parent!=dest.parent,
                       readback_verified=True,host_open_verified=False,**stats))
