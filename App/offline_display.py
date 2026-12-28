"""Bounded, on-demand snapshots of an isolated insert. No active desktop or DAW access."""
import base64
import hashlib
import os
from pathlib import Path
import struct
import subprocess
import sys
import zlib

from native_events import need


PHASES=('before','during','end','stopped')
MAX_PNG=4*1024*1024


def png(rgb):
    import numpy as np
    h,w,_=rgb.shape
    def chunk(tag,b):
        return struct.pack('>I',len(b))+tag+b+struct.pack('>I',zlib.crc32(b,zlib.crc32(tag)))
    lines=np.empty((h,1+w*3),dtype='uint8')
    lines[:,0]=0
    lines[:,1:]=rgb.reshape(h,-1)
    return (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>2I5B',w,h,8,2,0,0,0))
            +chunk(b'IDAT',zlib.compress(lines,3))+chunk(b'IEND',b''))


def observe(module,uid,packet,rate,frames,request):
    need(sys.platform in ('win32','darwin'),'Display observation requires Windows or macOS')
    worker='QQDaddyDisplay.exe' if os.name=='nt' else 'QQDaddyDisplay'
    exe=Path(getattr(sys,'_MEIPASS',Path(__file__).parent))/'instrument_host'/worker
    if not getattr(sys,'frozen',False) and os.environ.get('QQ_DADDY_DISPLAY_HOST'):
        exe=Path(os.environ['QQ_DADDY_DISPLAY_HOST'])
    need(exe.is_file(),'No private editor worker installed')
    packet.extend(struct.pack('<II',request['at_frame'],request['stop_ms']))
    try:
        child=subprocess.run([str(exe),'--display',str(module),uid],input=packet,
                             capture_output=True,timeout=26,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),
                             start_new_session=sys.platform=='darwin')
    finally:
        del packet[-8:]
    if child.returncode:
        message={21:'Offscreen editor unavailable',23:'Private worker unavailable',
                 24:'Worker isolation failed',25:'Editor timeout',26:'Desktop check failed'}
        raise ValueError(message.get(child.returncode,'Editor worker failed (%d)'%child.returncode))
    return decode(child.stdout,rate,frames,request)


def decode(raw,rate,frames,req):
    import numpy as np
    pos=8+8*frames
    need(raw[:4]==b'QDR1' and raw[pos:pos+4]==b'QDV1','Missing audio or editor reply')
    latency=struct.unpack_from('<I',raw,4)[0]
    y=np.frombuffer(raw,dtype='<f4',count=frames*2,offset=8).reshape(-1,2).copy()
    need(latency<=rate*5 and np.isfinite(y).all(),'Invalid observer audio')
    pos+=4
    region=req.get('region')
    images=[]
    records=[]
    last=None
    size=None
    png_size=0
    for stage in PHASES:
        w,h,at=struct.unpack_from('<III',raw,pos)
        pos+=12
        need(48<=w<=3840 and 32<=h<=2160 and w*h<=3600000 and pos+4*w*h<=len(raw),
             'Invalid frame dimensions')
        need((stage=='before' and at==0) or
             (stage=='during' and req['at_frame']<=at<req['at_frame']+512) or
             (stage in ('end','stopped') and at==frames+latency),'Invalid frame clock')
        need(size is None or size==[w,h],'Editor resized while sampling')
        size=[w,h]
        pixels=np.frombuffer(raw,dtype='uint8',count=4*w*h,offset=pos).reshape(h,w,4)
        pos+=4*w*h
        if region:
            x0,y0,rw,rh=[region[k] for k in ('x','y','width','height')]
            need(x0+rw<=w and y0+rh<=h,'Requested rectangle exceeds %d x %d client area'%(w,h))
            pixels=pixels[y0:y0+rh,x0:x0+rw]
        rgb=np.ascontiguousarray(pixels[:,:,2::-1])
        valid=int(rgb.max())-int(rgb.min())>4 and float(rgb[::3,::3].std())>1
        record=dict(phase=stage,processed_frames=at,
                    relative_seconds=round((at-req['preroll_frames'])/rate,6),
                    after_stop_ms=req['stop_ms'] if stage=='stopped' else None,
                    valid=valid,changed_from_previous=None)
        if valid:
            if last is not None:
                record['changed_from_previous']=not np.array_equal(last,rgb)
            record['pixel_sha256']=hashlib.sha256(rgb).hexdigest()
            if stage in req['phases']:
                raw_png=png(rgb)
                png_size+=len(raw_png)
                need(png_size<=MAX_PNG,'Choose a smaller display region or fewer images')
                record['image_index']=len(images)
                images.append(dict(type='image',mimeType='image/png',data=base64.b64encode(raw_png).decode('ascii')))
            last=rgb
        else:
            last=None
            record['reason']='Blank or uniform pixels. No usable image.'
        records.append(record)
    need(pos==len(raw),'Unexpected editor payload')
    during=records[2]['changed_from_previous']
    stop=records[3]['changed_from_previous']
    status='unsupported' if not images else ('partial' if len(images)<len(req['phases']) else 'captured')
    return y,latency,dict(status=status,client_size_px=size,region=region,
        during_to_end='pixels_changed' if during else 'refresh_unverified',
        stop_comparison='unknown' if stop is None else 'changed' if stop else 'unchanged_or_stale',
        note='Pixels alone do not prove a live meter, retained history or a measured value.',
        samples=records),images
