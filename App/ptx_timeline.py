"""Read-only audio timeline, little-endian Pro Tools 12 sessions.

Format reference and independent test oracle: ptformat by Damien Zammit and
Robin Gareus (https://github.com/zamaudio/ptformat, 4a6f535ac45f717d).
This bounded Python reader uses the PTX block layout, not a native library.
Physical channel assignments, fades and mixer membership are separate here.
"""
import re
import struct
from collections import Counter

MAX_FILE=64*1024*1024


def require(ok,msg='PTX 数据不完整或布局不受支持。'):
    if not ok:raise ValueError(msg)


def integer(buf,at,width=4):
    require(0<=at<=at+width<=len(buf) and width<=8)
    return int.from_bytes(buf[at:at+width],'little')


def text(buf,at):
    size=integer(buf,at)
    end=at+4+size
    require(size<=8192 and end<=len(buf))
    return buf[at+4:end].decode('utf-8').rstrip('\0'),end


def unpack(path):
    with path.open('rb') as stream:
        raw=bytearray(stream.read(MAX_FILE+1))
    require(128<=len(raw)<=MAX_FILE and raw[:19]==b'\x030010111100101011\x00\x05',
            '请选择本机已保存的 Pro Tools 12 小端 PTX 文件（最大 64 MiB）。')
    # Each 4096-byte page has its own byte mask in this session family.
    step=(-raw[19]*pow(11,-1,256))%256
    lookup=[bytes(c^key for c in range(256)) for key in range(256)]
    for start in range(4096,len(raw),4096):
        raw[start:start+4096]=raw[start:start+4096].translate(lookup[(start//4096*step)%256])
    end=integer(raw,27)
    require(31<end<len(raw) and raw[end]==90 and integer(raw,end+7,2)==2
            and end+7+integer(raw,end+3)==len(raw),'PTX 尾部索引有误。请等待工程保存完成。')
    return raw


def records(buf,start,types):
    """Reject invalid sizes, skip unknown blocks, never search inside a matched block."""
    pos=start
    steps=0
    while pos<len(buf):
        pos=buf.find(b'Z',pos)
        if pos<0 or pos+9>len(buf):break
        steps+=1
        require(steps<=250000,'PTX 记录数量超限。')
        layout,size,kind=struct.unpack_from('<HIH',buf,pos+1)
        end=pos+7+size
        if layout>255 or size<2 or end>len(buf):
            pos+=1
            continue
        if kind in types:yield kind,buf[pos+7:end]
        pos=end


def group(buf,kind,max_count=65535):
    count=integer(buf,2)
    require(count<=max_count)
    children=[b for _,b in records(buf,6,{kind})]
    require(len(children)==count,'PTX 记录数不符，请改用音频 AAF。')
    return children


def sources(buf):
    count=integer(buf,2)
    require(count<=65535)
    if not count:return []
    records_list=next(records(buf,6,{0x103a}),None)
    require(records_list)
    table=records_list[1]
    n=integer(table,7)
    require(n<=200000)
    i=11
    slots=[]
    for _ in range(n):
        name,i=text(table,i)
        require(i+9<=len(table))
        kind=bytes(table[i:i+4])
        i+=9
        if kind in (b'EVAW',b'WAVE',b'FFIA',b'AIFF',b'fFXM',b'MXFf') or (
            kind==b'\0'*4 and name.lower().endswith(('.wav','.aif','.aiff','.mxf'))):
            slots.append(name)
    require(len(slots)==count,'PTX 媒体表存在未知类型，无法可靠对应素材。')
    return slots


def region(entry):
    require(entry[2]==90 and integer(entry,9,2)==0x2628)
    limit=9+integer(entry,5)
    name,index=text(entry,11)
    require(index+5<=limit<=len(entry)-4)
    widths=[entry[index+k]>>4 for k in (1,2,3)]
    require(max(widths[:2])<=5 and widths[2]<=8 and index+5+sum(widths)<=limit)
    pos=index+5
    return (integer(entry,limit),integer(entry,pos,widths[0]),
            integer(entry,pos+widths[0],widths[1]),name)


def mixer_names(buf):
    if not buf:return None
    # Catalog entries include buses and empty tracks. Playlists may also
    # appear as ordinary audio rows in the separate media/channel table.
    groups=integer(buf,12)
    if groups not in (1,2):return None
    pos=22+groups*2
    names=[]
    try:
        for _ in range(integer(buf,18,2)):
            name,pos=text(buf,pos)
            names.append(name)
            pos+=23
    except (UnicodeError,ValueError):
        return None
    return Counter(names) if names else None


def parse(path):
    import ptx_details as details
    buf=unpack(path)
    wanted={3,0x2067,0x1028,0x1004,0x262a,0x1015,0x1054,0x2519,0x1018,0x1058,0x2637,0x2630,0x2624,0x2030,0x2028}
    parts={}
    for kind,b in records(buf,20,wanted):
        require(kind not in parts,'PTX 存在多个同类时间线。')
        parts[kind]=b
    require({3,0x1028,0x1004,0x262a,0x1015,0x1054}<=parts.keys(),
            '没有可识别的 PTX 音频时间线。请改用音频 AAF。')
    header=parts[3]
    host,j=text(header,3)
    version,_=text(header,j+16)
    generated=(host=='Pro Tools Studio' and version=='2024.10.2' and
               b'QQ Daddy Audio Export' in parts.get(0x2067,b'') and b'QQ-Daddy' in parts[0x1028])
    require(generated or host.startswith('Pro Tools') and re.fullmatch(r'12\.\d{1,3}(\.\d+){0,2}',version),
            '此版本的 PTX 布局尚未验证。当前试读 Pro Tools 12，请改用音频 AAF。')
    rate=integer(parts[0x1028],4)
    require(rate in (44100,48000,88200,96000,176400,192000),'不支持的 PTX 采样率。')
    names=sources(parts[0x1004])
    curves,definitions=details.data_tables(parts)
    entries=group(parts[0x262a],0x2629)
    regions=[region(b) for b in entries]
    unknown_fades=0
    channels=[]
    fades=0
    for b in group(parts[0x1054],0x1052,4096):
        title,j=text(b,2)
        n=integer(b,j)
        segments=[]
        transitions=[]
        count=0
        for _,item in records(b,j+4,{0x1050}):
            count+=1
            require(len(item) in ((49,) if generated else (44,48)) and item[2]==90 and integer(item,9,2)==0x104f,
                    '未验证的 PTX 剪辑布局。')
            # 12.5 uses a shorter record than 12.8. Reading +46 in a 44-byte
            # record reads the next block, making fade IDs look like region IDs.
            flag=item[43 if len(item)==44 else 46]
            require(flag in (0,1),'未知的 PTX 淡化标记。')
            idx=integer(item,13)
            at=integer(item,18,5)
            if flag:
                fades+=1
                transitions.append((at,idx))
                continue
            require(idx<len(regions) and at<=86400*rate,'PTX 区域索引或位置异常。')
            fid,off,length,clip=regions[idx]
            require(fid<len(names) and 0<length<=rate*86400,'PTX 素材引用或时长不受支持。')
            entry=entries[idx]
            link=integer(entry,5)+9
            gid=integer(entry,link-4) if len(entry)==link+23 else None
            gain=curves[gid] if gid is not None and gid<len(curves) else None
            meta=dict(gain=gain,gain_missing=gid not in (None,0xffffffff) and gain is None,
                      flag=item[11])
            segments.append((at,length,off,fid,clip,idx,meta))
        unknown_fades+=details.bind_fades(segments,transitions,definitions)
        require(count==n,'PTX 时间线计数不符。')
        channels.append((title,sorted(segments,key=lambda x:x[0])))
    mixer=mixer_names(parts.get(0x2519))
    tracks=[]
    excluded=[]
    used=set()
    for b in group(parts[0x1015],0x1014,4096):
        name,j=text(b,2)
        n=integer(b,j+1)
        require(0<n<=128)
        ids=[integer(b,j+5+2*k,2) for k in range(n)]
        require(all(i<len(channels) and i not in used for i in ids))
        used.update(ids)
        if not any(channels[i][1] for i in ids):continue
        if mixer and mixer[name]<=0:
            excluded.append(name)
            continue
        if mixer:mixer[name]-=1
        tracks.append((name,[channels[i][1] for i in ids]))
    plug=[]
    if 0x1018 in parts:
        for _,entry in records(parts[0x1018],6,{0x1017}):
            try:name,_=text(entry,3)
            except ValueError:continue
            if name and name not in plug:plug.append(name)
    info=dict(host=host,version=version,sample_rate=rate,media_references=len(names),
              region_records=len(regions),audio_channels=len(channels),
              fade_records=fades,fade_records_unmatched=unknown_fades,excluded_playlists=excluded,
              **details.describe(parts,tracks,rate),
              mixer_checked=mixer is not None,plugin_names=plug,ptx_writable=False)
    if generated:
        from ptxformatwriter import body_synth as bs
        data=bytes(buf)
        levels=bs.track_volumes(data)
        require(len(levels)==len(tracks) and all(-144<=x<=12 for x in levels))
        info['mix']=[dict(volume_db=[[0,db]],pan=[-100,100],mute=False) for db in levels]
        tempo=bs.tempo_map(data)
        require(len(tempo)==1 and 20<=tempo[0][0]<=360 and tempo[0][1]==0)
        info['fixed_bpm']=tempo[0][0]
        info['markers']=[]
        for mark in bs.markers(data):
            at=round(mark['tick']*60*rate/(bs.TICKS_PER_QUARTER*tempo[0][0]))
            info['markers'].append(dict(name=mark['name'],start_sample=at,end_sample=at))
        info['qq_daddy_export']=True
    return names,tracks,info
