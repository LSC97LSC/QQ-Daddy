"""Conservative offline edits of the saved Logic ProjectData, in a new package only."""
import hashlib
import os
import plistlib
import shutil
import stat
import struct
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from logicx import projectdata as fmt
from logicx.projectdata import ProjectData as PD, _u32 as u32
from daw2logic.logicx_channels import _arrange_channel_order

DATA = Path("Alternatives/000/ProjectData")
PPQ = 960
NOTE = {"pitch": (0,127), "velocity": (1,127), "start_tick": (0,0x3fff0000),
        "duration_ticks": (1,0x3fff0000)}


def need(ok, text):
    if not ok:
        raise ValueError(text)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def link(path):
    return path.is_symlink() or bool(getattr(path.lstat(), 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def location(raw, suffix='.logicx', new=False):
    need(type(raw) is str and 0 < len(raw) <= 4096, 'Expected a local path')
    p = Path(raw)
    need(p.is_absolute() and not p.as_posix().startswith('//') and ':' not in raw[len(p.anchor):]
         and p.suffix.lower() == suffix and '..' not in p.parts, 'Expected a local absolute '+suffix+' path')
    need(p.parent.is_dir() and not p.parent.resolve().as_posix().startswith('//'), 'Invalid parent directory')
    need(not any(x.suffix.lower()=='.logicx' for x in (*p.parents, *p.parent.resolve().parents, p.parent.resolve())),
         'Do not nest projects inside another Logic package')
    if new:
        need(not os.path.lexists(p), 'Choose a new destination. Existing files are never replaced.')
    else:
        need(p.exists() and not link(p) and (p.is_dir() if suffix=='.logicx' else p.is_file()),
             'Expected an unpacked Logic project folder or local exchange file')
    return p


def main_data(root):
    for path in (root/'Alternatives', (root/DATA).parent, root/DATA):
        need(path.exists() and not link(path), 'Expected Alternatives/000/ProjectData without links')
    p = root/DATA
    need(p.is_file() and 24 < p.stat().st_size <= 256*1024**2, 'Invalid ProjectData size')
    return p.read_bytes()


def layout(root):
    # Reject links (including junctions) before copying any file. Include other media unchanged.
    entries = {}
    def walk(path):
        for x in path.iterdir():
            need(not link(x), 'Linked bundle assets are not safe to duplicate automatically')
            info = x.stat()
            need(stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode), 'Unsupported package member')
            entries[x.relative_to(root)] = (info.st_size,info.st_mtime_ns,x.is_dir())
            if x.is_dir():
                walk(x)
    walk(root)
    return entries


def publish(staged, dest):
    need(not os.path.lexists(dest), 'Destination appeared during processing')
    # Windows refuses an existing destination. On macOS use RENAME_EXCL too.
    if os.sys.platform=='darwin':
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.renamex_np(os.fsencode(staged),os.fsencode(dest),4):
            raise OSError(ctypes.get_errno(), 'Unable to publish new Logic package')
    else:
        staged.rename(dest)


def label(raw, pos):
    n = struct.unpack_from('<H',raw,pos)[0]
    need(pos+2+n <= len(raw), 'Unrecognized string layout')
    s = raw[pos+2:pos+2+n]
    try:
        return s.decode('utf8')
    except UnicodeDecodeError:
        return s.decode('mac_roman')


def ascii_name(value):
    return type(value) is str and 0 < len(value) <= 100 and value.isascii() and value.isprintable() and bool(value.strip())


def integer(v, lo, hi):
    need(type(v) is int and lo <= v <= hi, f'Expected integer in {lo}..{hi}')
    return v


def bpm_value(v):
    need(type(v) in (int,float) and 20 <= v <= 300 and round(v,4)==v,
         'BPM must be 20..300 with at most four decimal places')
    return v


def note_values(v):
    need(type(v) is dict and set(v)==NOTE.keys(), 'Expected '+', '.join(NOTE))
    for key,(lo,hi) in NOTE.items():
        integer(v[key],lo,hi)
    need(v['start_tick']+v['duration_ticks']<=0x3fff0000, 'Note beyond supported timeline')


class Session:
    def __init__(self, raw, root=None, review=None):
        self.arrangement = None
        self.pd = PD.parse(raw)
        self.sha = digest(raw)
        self.rows = {}
        self.records = {}
        self.regions = {}
        self.warnings = []
        self.tempo_event = None
        self.events = {}
        recs = self.pd.records
        need(recs and recs[0].tag==b'gnoS' and self.pd.serialize()==raw, 'Unrecognized Logic container')
        self.known = raw[4:6] in (b'\xcf\x09', b'\xd0\x09')
        import logic_reader as arrangement
        expanded = arrangement.extended(raw,self.pd)
        need(review is None or expanded,'Logic 核对项仅适用于扩展编排。')
        if expanded:
            self.known = False
        if not self.known:
            self.warnings.append('Extended arrangement is read-only.' if expanded else
                                 'Unverified ProjectData revision. Recognized fields are read-only.')
        self._tempo()
        if expanded:
            arrangement.populate(self,arrangement.decode(root,raw,self.pd,review))
            return
        channels = _arrange_channel_order(self.pd)
        mapped = defaultdict(list)
        for rec in recs:
            if rec.tag in (b'ivnE',b'qeSM',b'qSvE'):
                mapped[rec.tag,u32(rec.raw,8)].append(rec)
        self.tracks = {}
        for ch in dict.fromkeys(channels):
            ivs = mapped[b'ivnE',ch]
            if len(ivs)!=1 or len(ivs[0].raw)<196:
                self.warnings.append('Unmapped channel '+str(ch))
                continue
            iv = ivs[0]
            tname = label(iv.raw,194) or f'Channel {ch:x}'
            tid = f'track/{ch:x}'
            self.tracks[ch] = (tid,tname)
            writable = ['name'] if channels.count(ch)==1 and iv.raw[4:8]==bytes.fromhex('0c001400') and tname.isascii() else []
            self.add(tid,'track',tname,dict(name=tname),writable,iv,track_id=tid)
        self._regions(mapped,channels)
        if not self.tracks:
            self.warnings.append('No supported arrange channels were recognized.')

    def add(self,key,kind,track,values,writable,record=None,**extra):
        need(key not in self.rows,'Ambiguous object identifier')
        self.rows[key] = dict(id=key,kind=kind,track=track,values=values,
                              writable=writable if self.known else [],**extra)
        self.records[key] = record

    def _tempo(self):
        matches = [r for r in self.pd.records if r.tag==b'qSvE' and r.raw[6:8]==b'\x03\0'
                   and r.raw[36:40]==b'\x60\0\0\0']
        if len(matches)!=1:
            self.warnings.append('Tempo record is missing or ambiguous.')
            return
        r = matches[0]
        events = PD.decode_tempo_events(r.raw)
        for i,(pos,flag,bpm,_) in enumerate(events):
            tick = pos-PD.TEMPO_ORIGIN
            can = (len(events)==1 and tick==0 and len(r.raw)==84 and r.raw[-16:]==PD.TEMPO_TAIL
                   and all(u32(self.pd.records[0].raw,o)==bpm for o in PD.GNOS_TEMPO_RELOFFS))
            if can:self.tempo_event = r
            self.add(f'tempo/{i}','tempo','',dict(start_tick=tick,bpm=bpm/10000),['bpm'] if can else [],r)

    def _regions(self,mapped,channels):
        aq = PD._arrange_audio_evsq(self.pd.records)
        if aq is None:
            self.incomplete_midi = True
            self.warnings.append('Arrange sequence not recognized.')
            return
        buf = self.pd.records[aq].raw[36:]
        places = defaultdict(list)
        for off in range(0,len(buf)-79,80):
            event = buf[off:off+80]
            kind = u32(event,0)
            if kind not in (0x20,0x24):
                self.incomplete_midi = True
                self.warnings.append('Unsupported arrange event. Later regions omitted.')
                break
            # Audio +0x10 is not the channel. Resolve the 1-based arrange row.
            position = event[PD.PLACEMENT_TRACK_OFF]
            if not 1<=position<=len(channels):
                self.incomplete_midi = True
                self.warnings.append('Unrecognized track position. Region omitted.')
                continue
            ch = channels[position-1]
            if kind==0x20 and ch!=u32(event,16)<<16:
                self.incomplete_midi = True
                self.warnings.append('MIDI region channel mismatch. Region omitted.')
                continue
            start = u32(event,4)-PD.AUDIO_REGION_ORIGIN
            if kind==0x24:
                tid,name = self.tracks.get(ch,('', ''))
                self.add(f'audio/{off//80}','audio_region',name,dict(start_tick=start),[],track_id=tid)
            else:
                places[u32(event,32)<<16].append((ch,start))
        for cluster,location_list in places.items():
            regs,seqs = mapped[b'qeSM',cluster],mapped[b'qSvE',cluster]
            if len(location_list)!=1 or len(regs)!=1 or len(seqs)!=1:
                self.incomplete_midi = True
                self.warnings.append(f'Shared or ambiguous MIDI region {cluster:x} omitted.')
                continue
            ch,start = location_list[0]
            if ch not in self.tracks or start<0:
                self.incomplete_midi = True
                self.warnings.append(f'No unique track for MIDI region {cluster:x}.')
                continue
            tid,tname = self.tracks[ch]
            region,seq = regs[0],seqs[0]
            b = region.raw
            if b[4:8]!=bytes.fromhex('05001700') or seq.raw[4:8]!=bytes.fromhex('01001700') or len(b)<60:
                self.incomplete_midi = True
                self.warnings.append(f'Unsupported region schema {cluster:x}.')
                continue
            title = label(b,52)
            size = struct.unpack_from('<H',b,52)[0]
            shift = size + size%2 - 6
            if len(b)<288+shift or u32(b,284+shift)!=start:
                self.incomplete_midi = True
                self.warnings.append(f'Unsupported region geometry {cluster:x}.')
                continue
            span = u32(b,120+shift)
            rid = f'region/{cluster:x}'
            payload = seq.raw[36:]
            simple = (len(payload)%32==16 and payload[-16:]==PD.NOTE_QSVE_TAIL and span>0)
            blocks = [payload[i:i+32] for i in range(0,len(payload)-16,32)] if simple else []
            simple = simple and all(0x90<=e[0]<=0x9f and e[1:4]==bytes(3) and e[23]==0x89 and e[15]==(129 if i==len(blocks)-1 else 1)
                                    and 0<=e[12]<=127 and 1<=e[11]<=127 and u32(e,4)>=38400 and u32(e,28)>0
                                    for i,e in enumerate(blocks))
            self.add(rid,'region',tname,dict(name=title,start_tick=start,duration_ticks=span),
                     ['name'] if title.isascii() else [],region,track_id=tid,
                     editable_notes=bool(simple and self.known))
            if not simple:
                from logic_controls import attach
                if self.known and attach(self,rid,tid,tname,start,span,payload):
                    continue
                self.incomplete_midi = True
                self.warnings.append(rid+': mixed or unsupported MIDI events retained without note editing.')
                continue
            self.regions[rid] = seq
            self.events[rid] = list(map(bytearray,blocks))
            for i,e in enumerate(blocks):
                key = f'{rid}/note/{i}'
                self.add(key,'note',tname,dict(start_tick=start+u32(e,4)-38400,duration_ticks=u32(e,28),
                         pitch=e[12],velocity=e[11],channel=(e[0]&15)+1),list(NOTE),e,track_id=tid,region_id=rid)

    def report(self):
        diag = {}
        if getattr(self,'incomplete_midi',False):
            diag.update(parse_status='partial',transfer_ready=False)
        if self.arrangement:
            from logic_reader import readiness, gaps
            from logic_audit import describe
            stats = self.arrangement[3]
            diag['logic_diagnostics']=describe(self.arrangement[0],stats)
            diag.update(logic_arrangement=stats,transfer_ready=readiness(stats),read_only=True,
                        gap_count=gaps(stats),parse_status='partial' if gaps(stats) else 'read')
        return dict(**diag,source_sha256=self.sha,hash_scope='Alternatives/000/ProjectData',
                    ppq=PPQ,alternative='000',counts=dict(Counter(r['kind'] for r in self.rows.values())),
                    warnings=self.warnings,format='Logic Pro',experimental=True,
                    projectdata_revision=self.pd.root_header[4:6].hex(),logic_open_verified=False)

    def query(self,q):
        limit = integer(q.get('limit',50),1,100)
        offset = integer(q.get('offset',0),0,10**9)
        rows = [r for r in self.rows.values() if all(k not in q or q[k]==r[k] for k in ('kind','id'))
                and ('track' not in q or q['track'] in (r['track'],r.get('track_id')))
                and ('parameter' not in q or q['parameter'] in r['values'])]
        return dict(items=rows[offset:offset+limit],total=len(rows),
                    next_offset=offset+limit if offset+limit<len(rows) else None)

    def edit(self,q):
        need(self.known, 'This ProjectData revision is read-only')
        dirty = set()
        seen = set()
        replacements = {}
        tempo = None
        if q['op']=='apply':
            changes = q.get('changes')
            need(type(changes) is list and 1<=len(changes)<=2048,'Expected 1..2048 changes')
            for change in changes:
                need(type(change) is dict and change.keys()=={'id','parameter','value','expect'},'Invalid edit')
                key,k,v = change['id'],change['parameter'],change['value']
                row = self.rows.get(key)
                need(row and k in row['writable'], 'Unknown or non-writable field')
                need((key,k) not in seen, 'Duplicate edit')
                seen.add((key,k))
                old = row['values'][k]
                need(type(change['expect']) is not bool and change['expect']==old,'Expected value changed')
                if row['kind']=='note':
                    integer(v,*NOTE[k])
                    rid = row['region_id']
                    dirty.add(rid)
                    replacements.setdefault(key,{a:row['values'][a] for a in NOTE})[k] = v
                elif k=='bpm':
                    tempo = bpm_value(v)
                    song,ev = bytearray(self.pd.records[0].raw),bytearray(self.tempo_event.raw)
                    for pos in PD.GNOS_TEMPO_RELOFFS:
                        struct.pack_into('<I',song,pos,round(v*10000))
                    struct.pack_into('<I',ev,PD.QSVE_TEMPO_OFF,round(v*10000))
                    self.pd.records[0].raw = bytes(song)
                    self.tempo_event.raw = bytes(ev)
                elif k=='name':
                    need(ascii_name(v),'Use a printable ASCII name up to 100 characters')
                    rec = self.records[key]
                    fn = fmt._set_ivne_name if row['kind']=='track' else fmt._set_region_name
                    rec.raw = fn(rec.raw,v)
            for key,n in replacements.items():
                rid = self.rows[key]['region_id']
                ev = self.events[rid][int(key.rsplit('/',1)[1])]
                self.put_note(rid,n,ev)
            count = len(changes)
        else:
            inserts,deletes = q.get('insert',[]),q.get('delete',[])
            need(type(inserts) is list and type(deletes) is list and 1<=len(inserts)+len(deletes)<=2048,
                 'Expected 1..2048 note operations')
            need(len(set(deletes))==len(deletes),'Duplicate note deletion')
            for key in deletes:
                r = self.rows.get(key)
                need(r and r['kind']=='note' and r['region_id'] in self.events,'Expected an editable note ID')
                rid = r['region_id']
                self.events[rid][int(key.rsplit('/',1)[1])] = None
                dirty.add(rid)
            for item in inserts:
                need(type(item) is dict and item.get('region_id') in self.regions,'Expected editable region_id')
                rid = item['region_id']
                n = {k:v for k,v in item.items() if k!='region_id'}
                ev = bytearray(PD._enc_note_event(0,60,90,1,False))
                self.put_note(rid,n,ev)
                self.events[rid].append(ev)
                dirty.add(rid)
            count = len(deletes)+len(inserts)
        for rid in dirty:
            blocks = [e for e in self.events[rid] if e is not None]
            blocks.sort(key=lambda e:u32(e,4))
            for i,e in enumerate(blocks):
                e[15] = 129 if i==len(blocks)-1 else 1
            self.events[rid] = blocks
            self.regions[rid].raw = self.reframe(self.regions[rid].raw,blocks)
        raw = self.pd.serialize()
        actual = Session(raw)
        for rid in dirty:
            need(actual.events.get(rid)==self.events[rid],'Region readback failed')
        if q['op']=='apply':
            for change in changes:
                key,k = change['id'],change['parameter']
                if self.rows[key]['kind']!='note':
                    need(actual.rows[key]['values'][k]==change['value'],'Field readback failed')
        return raw,tempo,count

    def put_note(self,rid,n,ev):
        note_values(n)
        region = self.rows[rid]['values']
        pos = n['start_tick'] - region['start_tick']
        need(0<=pos<region['duration_ticks'],'Note must start inside its MIDI region')
        ev[12] = n['pitch']
        if ev[11]!=n['velocity']:
            ev[10],ev[11] = 0,n['velocity']
        struct.pack_into('<I',ev,4,38400+pos)
        struct.pack_into('<I',ev,28,n['duration_ticks'])

    @staticmethod
    def reframe(raw,blocks):
        head = bytearray(raw[:36])
        body = b''.join(blocks) + PD.NOTE_QSVE_TAIL
        struct.pack_into('<I',head,28,len(body))
        return bytes(head) + body


def update_metadata(path,bpm):
    if not path.is_file():
        return
    raw = path.read_bytes()
    data = plistlib.loads(raw)
    data['BeatsPerMinute'] = float(bpm)
    path.write_bytes(plistlib.dumps(data,fmt=plistlib.FMT_BINARY if raw.startswith(b'bplist') else plistlib.FMT_XML,
                                  sort_keys=False))
    need(plistlib.loads(path.read_bytes())['BeatsPerMinute']==bpm,'Tempo metadata mismatch')


def check_fields(q,keys):
    need(not (set(q)-set(keys)-{'op'}),'Unexpected arguments for Logic operation')


def execute(q,version):
    op = q['op']
    if op in ('logic.create','logic.import'):
        from logic_import import generate
        return dict(version=version,result=generate(q))
    need(op in ('summary','query','apply','logic.notes'),'Use summary, query, apply or logic.notes for Logic')
    src = location(q['source'])
    alternatives = [x.name for x in (src/'Alternatives').iterdir() if x.name.isdecimal()]
    raw=main_data(src)
    if op=='query' and q.get('kind')=='au':
        check_fields(q,['source','id','track','kind','parameter','limit','offset'])
        from logic_au import query
        return query(raw,q,version,alternatives)
    session = Session(raw,src)
    info = session.report()
    if len(alternatives)>1:
        info['warnings'].append('Only alternative 000 is inspected. Multiple alternatives are read-only.')
        for r in session.rows.values():
            r['writable'] = []
            if 'editable_notes' in r:r['editable_notes'] = False
    if op=='summary':
        check_fields(q,['source'])
        return dict(info,version=version)
    if op=='query':
        check_fields(q,['source','id','track','kind','parameter','limit','offset'])
        return dict(info,version=version,**session.query(q))
    check_fields(q,['source','source_sha256','destination']+(['changes'] if op=='apply' else ['insert','delete']))
    need(alternatives==['000'],'Choose a single-alternative project')
    dest = location(q['destination'],new=True)
    need(q.get('source_sha256')==session.sha,'ProjectData changed. Query again.')
    raw,bpm,count = session.edit(q)
    original = layout(src)
    need(not any(p.name in ('.lock','ProjectData.lock') for p in original), 'Please close the Logic project before making an edited copy')
    with tempfile.TemporaryDirectory(dir=dest.parent,prefix='.qq-logic-') as work:
        stage = Path(work)/dest.name
        shutil.copytree(src,stage,symlinks=True)
        layout(stage)
        need(digest(main_data(stage))==session.sha,'Source changed while copying')
        (stage/DATA).write_bytes(raw)
        if bpm is not None:update_metadata((stage/DATA).with_name('MetaData.plist'),bpm)
        data = main_data(stage)
        need(raw==data and original==layout(src) and digest(main_data(src))==session.sha,
             'Readback failed or source changed during copy')
        receipt = Session(data).report()
        publish(stage,dest)
    return dict(info,version=version,result=dict(receipt,destination=str(dest),verified=True,
                changes=count,requery_required=True))
