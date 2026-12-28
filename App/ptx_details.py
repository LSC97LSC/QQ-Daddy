"""Optional Pro Tools 12 audio edit metadata. Unknown layouts never supply guessed values."""
import math
import struct
from collections import defaultdict
from ptx_timeline import integer, text, records, group, require


def optional(fn, default, *args):
    try:
        return fn(*args)
    except (ValueError, IndexError, KeyError, StopIteration, struct.error):
        return default


def gain_table(buf):
    count=integer(buf,2)
    require(count<=100000)
    start=6
    curves=[]
    for _ in range(count):
        length=integer(buf,start+4)+8
        end=start+length
        require(length>=30 and end<=len(buf))
        g=buf[start:end]
        count=integer(g,10)
        require(g[:4]==b'\x01F\x01\0' and integer(g,14,2)==4 and 0<count<=65536
                and integer(g,16,2)+1==count and length==22+8*count)
        pts=list(struct.iter_unpack('<If',g[22:]))
        require(pts[0][0]==0 and all(-150<=v<=60 and math.isfinite(v) for _,v in pts)
                and all(x[0]<y[0] for x,y in zip(pts,pts[1:])))
        curves.append(pts)
        start=end
    return curves


def fade(b):
    require(b[:2]==b'/&' and b[6]==0 and b[8:10]==b'\0\0')
    left,width=b[7]&15,b[7]>>4
    require(left<=5 and 1<=width<=5)
    pre=integer(b,10,left)
    n=integer(b,10+left,width)
    j=10+left+width
    kind=b[j]
    require(0<=pre<=n and n>0 and (kind==1 or kind==2 and pre==n or kind==3 and pre==0))
    return pre,n,kind,b[j+1]


def data_tables(parts):
    curves=optional(gain_table,[],parts.get(0x2637,b''))
    table=optional(group,[],parts.get(0x2630,b''),0x262f)
    return curves,[optional(fade,None,b) for b in table]


def bind_fades(segments,transitions,definitions):
    # A PT splice is an anchor with a pre-roll, not a third source clip.
    # Resolve it on its own physical channel before comparing stereo legs.
    from bisect import bisect_left
    heads=defaultdict(list)
    tails=defaultdict(list)
    for s in segments:
        heads[s[0]].append(s)
        tails[s[0]+s[1]].append(s)
    ends=sorted(tails)
    unmatched=0
    for at,idx in transitions:
        f=definitions[idx] if idx<len(definitions) else None
        if not f:
            unmatched+=1
            continue
        left,n,kind,shape=f
        before=tails.get(at,[])
        after=heads.get(at,[])
        if kind==1 and not before:
            i=bisect_left(ends,at)
            if i and ends[i-1]>at-left:
                before=tails[ends[i-1]]
        if (kind!=3 and len(before)!=1) or (kind!=2 and len(after)!=1):
            unmatched+=1
            continue
        edge=(at-left,at-left+n,kind,shape)
        pairs=[]
        if kind!=3:pairs.append((before[0][-1],'out'))
        if kind!=2:pairs.append((after[0][-1],'in'))
        if any(key in meta for meta,key in pairs):
            unmatched+=1
            continue
        for meta,key in pairs:meta[key]=edge
    return unmatched


def child(b,kind):
    return next(q for _,q in records(b,2,{kind}))


def lane(b):
    if integer(b,0,2)==0x260c:
        b=child(b,0x260a)
    require(b[2:6]==b'\x01F\x01\0' and integer(b,16,2)==2)
    n=integer(b,12)
    require(1<=n<=65536 and integer(b,18,2)==n-1 and len(b)==32+(n-1)*6)
    pts=list(struct.iter_unpack('<Ih',b[24:-2]))
    require(pts[0][0]==0 and all(x[0]<=y[0] for x,y in zip(pts,pts[1:])))
    return pts


def mixer_identities(buf):
    groups=integer(buf,12)
    require(groups in (1,2))
    pos=22+groups*2
    by_id={}
    for _ in range(integer(buf,18,2)):
        name,pos=text(buf,pos)
        require(pos+23<=len(buf))
        uid=bytes(buf[pos+2:pos+18])
        require(any(uid) and uid not in by_id)
        by_id[uid]=name
        pos+=23
    return by_id


def channel_controls(block,by_id):
    record=child(block,0x261b)
    uid=bytes(child(child(record,0x102d),0x2619)[-16:])
    name=by_id[uid]
    data=child(record,0x260d)
    lanes=[v for k,v in records(data,2,{0x260a,0x260c}) if k==0x260a or len(v)>10]
    require(len(lanes) in (4,5) and all(integer(v,0,2)==0x260a for v in lanes[:2])
            and all(integer(v,0,2)==0x260c for v in lanes[2:-1]))
    volume=lane(lanes[0])
    require(all(-1440<=v<=120 for _,v in volume))
    pan=[optional(lane,[],v) for v in lanes[2:-1]]
    pans=[x[0][1] for x in pan if x and all(-100<=v<=100 and v==x[0][1] for _,v in x)]
    mute=optional(lane,[],lanes[1])
    return name,dict(volume_db=[[x,v/10] for x,v in volume],pan=pans if len(pans)==len(pan) else [],
                     mute=bool(mute[0][1]) if len(mute)==1 and mute[0][1] in (0,1) else None)


def controls(parts):
    ids=optional(mixer_identities,{},parts.get(0x2519,b''))
    result={}
    for _,b in records(parts.get(0x2624,b''),2,{0x261c}):
        pair=optional(channel_controls,None,b,ids)
        if pair:
            name,mix=pair
            result[name]=mix if name not in result else None
    return result


def markers(buf,rate):
    result=[]
    for _,b in records(buf,6,{0x2077}):
        if b[4:8]!=b'\x03\x01\0\0':continue
        title,pos=text(b,8)
        at,end=integer(b,pos,8),integer(b,pos+8,8)
        if title and at<=end<=rate*86400 and not any(ord(c)<32 for c in title):
            result.append(dict(name=title[:256],start_sample=at,end_sample=end))
    return sorted(result,key=lambda x:x['start_sample'])


def fixed_bpm(buf):
    if len(buf)==95 and buf[2:7]==b'Tempo' and buf[21:26]==b'Const' and integer(buf,13)==1:
        bpm=struct.unpack_from('<d',buf,61)[0]
        if 1<=bpm<=1000:return bpm


def describe(parts,tracks,rate):
    mapping=controls(parts)
    return dict(mix=[mapping.get(name) for name,_ in tracks],
                markers=optional(markers,[],parts.get(0x2030,b''),rate),
                fixed_bpm=fixed_bpm(parts.get(0x2028,b'')))

