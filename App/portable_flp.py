"""FL Studio native pattern and arrangement index. Layout reference: github.com/demberto/PyFLP, pyflp/pattern.py."""
import math
import struct

from parameter_model import Index, Row

# Byte offsets inside the 24-byte FL Studio 20 piano-roll note record.
FIELDS = {'position_ticks': (0,4,0,0xffffffff), 'duration_ticks': (8,4,1,0xffffffff),
          'key': (12,2,0,131), 'fine_pitch': (16,1,0,240), 'release': (18,1,0,128),
          'pan': (20,1,0,128), 'velocity': (21,1,0,128)}


def index_flp(data):
    if len(data)<22 or data[:10]!=b'FLhd\x06\x00\x00\x00\x00\x00' or data[14:18]!=b'FLdt':
        raise ValueError('Expected a full FL Studio song project')
    if int.from_bytes(data[18:22],'little') != len(data)-22:
        raise ValueError('Incomplete FL Studio event stream')
    idx=Index()
    idx.ppq=int.from_bytes(data[12:14],'little')
    idx.bpm=None
    idx.channels={}
    idx.arrangements={}
    idx.active=0
    idx.patterns={}
    idx.fl_version=None
    major=flags=0
    pos=22
    pattern=1
    channel=arr=lane=None
    def text():
        return data[pos:end].decode('utf-16le','replace').rstrip('\0')[:4096]
    while pos<len(data):
        event=data[pos]
        pos+=1
        if event==172 and major==26:
            if data[pos:pos+3]==b'\1\1\0':length=3
            elif data[pos:pos+5]==b'\0\1\0\0\0':length=5
            else:raise ValueError('Unknown FL 26 event 172 layout')
        elif event<192:
            length=1 << (event//64)
        else:
            length=0
            for shift in range(0,35,7):
                if pos>=len(data):raise ValueError('Truncated FL Studio event size')
                byte=data[pos]
                pos+=1
                length |= (byte & 127) << shift
                if byte<128:break
            else:raise ValueError('Invalid FL Studio event size')
        end=pos+length
        if end>len(data):raise ValueError('Truncated FL Studio event')
        value=int.from_bytes(data[pos:end],'little') if length<=5 else None
        if event==199:
            if idx.fl_version or length>64:raise ValueError('Invalid FL version field')
            idx.fl_version=data[pos:end].rstrip(b'\0').decode('ascii')
            major=int(idx.fl_version.split('.')[0])
            if major not in (20,21,24,25,26):raise ValueError('Unsupported FL Studio build')
        elif event==169:flags=value
        elif event==156:idx.bpm=value/1000
        elif event==65:pattern=value
        elif event==193:idx.patterns[pattern]=text()
        elif event==64:channel=idx.channels.setdefault(value,{})
        elif event in (236,99,100):
            channel=lane=None
            if event==99:
                arr_id=value
                arr=idx.arrangements.setdefault(value,dict(names={},clips=[]))
            else:
                arr=None
                if event==100:idx.active=value
        elif event==21 and channel is not None:channel['type']=value
        elif event==203 and channel is not None:channel['name']=text()
        elif event==201 and channel is not None:channel['plugin']=text()
        elif event==196 and channel is not None:channel['path']=text()
        elif event==238 and arr is not None and length>=4:lane=struct.unpack_from('<I',data,pos)[0]
        elif event==239 and arr is not None and lane:arr['names'][lane]=text()
        elif event==233 and length:
            stride={20:32,21:60,24:80,25:80,26:88}.get(major)
            if major>=24:stride={7:80,15:88}.get(flags,stride)
            if not stride or length%stride or arr is None:
                raise ValueError('Unrecognized FL Playlist layout. Export a MIDI or WAV copy.')
            for at in range(pos,end,stride):
                start,base,item,size,rev=struct.unpack_from('<IHHIH',data,at)
                if base!=20480 or rev>499:raise ValueError('Unexpected FL Playlist record')
                mask=struct.unpack_from('<H',data,at+18)[0]
                off=struct.unpack_from('<i' if item>base else '<f',data,at+24)[0]
                if not math.isfinite(off):off=0
                clip=dict(lane=500-rev,position_ticks=start,duration_ticks=size,muted=bool(mask&0x2000),
                          offset=max(0,off),offset_unit='ticks' if item>base else 'native',arrangement=arr_id)
                clip['pattern' if item>base else 'rack_channel']=item-base if item>base else item
                arr['clips'].append(clip)
                idx.add(Row('clip/'+str(at),'Playlist '+str(500-rev),'playlist_item',clip))
                if len(idx.rows)>500000:raise ValueError('Too many FL records')
        elif event==224 and length:
            if not major or not pattern or length%24:raise ValueError('Unrecognized piano-roll note layout')
            for start in range(pos,end,24):
                rack=struct.unpack_from('<H',data,start+6)[0]
                row=idx.add(Row('note/'+str(start),f'pattern-{pattern}/channel-{rack}','note',
                                dict(pattern=pattern,rack_channel=rack,ppq=idx.ppq)))
                for key,(off,width,low,high) in FIELDS.items():
                    at=start+off
                    val=int.from_bytes(data[at:at+width],'little')
                    row.values[key]=val
                    if low<=val<=high:row.setters[key]=(at,at+width,('int',low,high))
                if len(idx.rows)>500000:raise ValueError('Too many FL records')
        pos=end
    if not major or not idx.ppq:raise ValueError('Missing FL Studio version or PPQ')
    if idx.bpm:idx.add(Row('tempo','Project','tempo',dict(bpm=idx.bpm)))
    for rack,ch in idx.channels.items():
        idx.add(Row(f'channel/{rack}',ch.get('name') or f'Channel {rack+1}','channel',dict(ch,rack_channel=rack)))
    for row in idx.rows.values():
        if row.kind=='note':
            info=idx.channels.get(row.values['rack_channel'],{})
            if info.get('name'):row.track=info['name']
    return idx
