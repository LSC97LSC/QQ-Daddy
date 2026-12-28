"""Lossless, seekable capture of the original Prism v4 PITCH matrix."""
import base64
import hashlib
import math
from pathlib import Path
import re
import struct
import zlib

import numpy as np

ROWS = 88
FRAMES_PER_TILE = 1024
FRAME_SECONDS = .024
INLINE_BYTES = 4*1024*1024
MAX_PART_BYTES = 256*1024*1024
PRISM_GRID_PROFILES = {'general', 'ac piano', 'guitar dist'}


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _png(alpha):
    height,width=alpha.shape
    def chunk(tag,data):
        return struct.pack('>I',len(data))+tag+data+struct.pack('>I',zlib.crc32(tag+data)&0xffffffff)
    scan=b''.join(b'\0'+row.tobytes() for row in alpha[::-1])
    # PNG grayscale is the (uncoloured) alpha mask below. An indexed image gives
    # even old JUCE hosts the exact 8-bit alpha without premultiplication loss.
    return (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>2I5B',width,height,8,3,0,0,0))
            +chunk(b'PLTE',b'\xff\xff\xff'*256)+chunk(b'tRNS',bytes(range(256)))
            +chunk(b'IDAT',zlib.compress(scan,6))+chunk(b'IEND',b''))


def alpha_plane(matrix):
    # In the measured 1.0.1 general renderer the default gate is zero, followed
    # by a float32 multiply by 255 and nearest-even rounding.
    value=np.nan_to_num(matrix,copy=True,nan=0.,neginf=0.,posinf=1.).clip(0.,1.)
    return np.rint(np.square(value)*np.float32(255.)).astype('uint8')


class _Blocks:
    def __init__(self,directory,token):
        self.directory=directory
        self.token=token
        self.file=None
        self.index=0

    def add(self,data):
        if self.directory is None:
            return {'base64':base64.b64encode(data).decode('ascii')}
        if self.file is None or self.file.tell()+len(data)>MAX_PART_BYTES:
            if self.file is not None:
                self.file.close()
            name=f'Pitch-{self.token}-{self.index}.qqpitch'
            self.index+=1
            self.file=(self.directory/name).open('xb')
            self.file.write(b'QQPITCH1')
        at=self.file.tell()
        self.file.write(data)
        return {'file':Path(self.file.name).name,'offset':at,'length':len(data)}

    def close(self):
        if self.file is not None:
            self.file.close()


def capture(archive,index,duration,*,directory=None,final_directory=None):
    from edit.archive_notes import _document, _records
    from prism_read import regions, groups, profile_for
    doc=_document(archive)
    region=list(regions(doc))[index][1]
    group_rows=groups(doc)
    profile=profile_for(region,group_rows)
    settings=next((g for g in group_rows if g.get('GroupName')==region['sequence_name']),{})
    fields=region['analysis_fields']
    result={'wave_colour':int(fields.get('colour_argb','0xff80aaa8'),0),
            'prism_defaults':{
                'profile':profile,'note_start':fields.get('note_start'),
                'pitch':settings.get('ShowNotes','0')=='1','midi':settings.get('ShowMidi','1')=='1',
                'listen_audio':settings.get('PlayAudio','1')=='1','listen_midi':settings.get('PlayMidi','0')=='1'}}
    for field,xml in (('audio_gain','AudioPlayVol'),('midi_gain','MidiVol')):
        try:
            gain=float(settings.get(xml,1.))
            if math.isfinite(gain) and 0<=gain<=2:
                result['prism_defaults'][field]=gain
        except (ValueError,TypeError):
            pass
    exceptions=[{'index':i,'record_le_hex':raw.hex()} for i,(note,raw) in
                enumerate(zip(region['note_lists'][0],_records(archive,region))) if not math.isfinite(note['volume'])]
    if exceptions:
        result['prism_unplayable_notes']=exceptions
    meta=region['matrices'].get('note')
    if not meta or meta['dtype']!='<f4' or not meta['cols'] or not meta['rows']:
        return result
    rows,cols=meta['rows'],meta['cols']
    blob=memoryview(archive)[meta['offset']:meta['offset']+4*rows*cols]
    matrix=np.frombuffer(blob,dtype='<f4').reshape(rows,cols)
    return capture_matrix(matrix, result=result, profile=profile, calibrated=profile in PRISM_GRID_PROFILES and rows==ROWS,
                          codec='prism-f32le-tiles-1', directory=directory, final_directory=final_directory)


def capture_matrix(matrix, *, result=None, profile='general', calibrated=True, frame_seconds=FRAME_SECONDS,
                   first_seconds=0., codec='qq-f32le-tiles-1', directory=None, final_directory=None):
    result = {} if result is None else result
    matrix=np.ascontiguousarray(matrix,dtype='<f4')
    rows,cols=matrix.shape
    signature=_sha(memoryview(matrix).cast('B'))
    tiled=directory is not None and matrix.nbytes>INLINE_BYTES
    blocks=_Blocks(Path(directory) if tiled else None,signature[:24])
    source={'format':codec,'dtype':'<f4','rows':rows,'columns':cols,
            'order':'ascending-row,ascending-frame','sha256':signature,'profile':profile,'tiles':[]}
    if tiled and final_directory:
        source['directory']=str(Path(final_directory).resolve())
    if calibrated:
        source.update(first_midi=21,frame_seconds=frame_seconds,first_center_seconds=first_seconds)
    try:
        for start in range(0,cols,FRAMES_PER_TILE):
            group=matrix[:,start:start+FRAMES_PER_TILE]
            data=np.ascontiguousarray(group).tobytes()
            item={'first':start,'columns':group.shape[1],'sha256':_sha(data),
                  'float_data':blocks.add(zlib.compress(data,6))}
            if calibrated:
                png=_png(alpha_plane(group))
                item['image']=dict(**blocks.add(png),sha256=_sha(png))
            source['tiles'].append(item)
    finally:
        blocks.close()
    result['pitch_native']=source
    if tiled and calibrated:
        # A compact embedded overview remains usable when only the DAW project
        # travels. Zoomed views use the colocated native tiles whenever available.
        group=max(1,math.ceil(cols/2048))
        peak=np.fmax.reduceat(matrix,np.arange(0,cols,group),axis=1)
        png=_png(alpha_plane(peak))
        result['pitch_map']={'columns':peak.shape[1],'frame_seconds':frame_seconds*group,
                             'first_seconds':first_seconds-frame_seconds/2,
                             'png':base64.b64encode(png).decode('ascii')}
        result['pitch_native']['overview_only_without_sidecar']=True
    return result


def read_bytes(ref,score_path,source,max_size):
    if 'base64' in ref:
        text=ref['base64']
        if not isinstance(text,str) or len(text)>4*(max_size//3+2):
            raise ValueError('Invalid embedded pitch block')
        blob=base64.b64decode(text,validate=True)
    else:
        name=ref['file']
        if not isinstance(name,str) or re.fullmatch(r'Pitch-[a-f0-9]{24}-[0-9]+\.qqpitch',name) is None:
            raise ValueError('Invalid pitch sidecar name')
        at,size=ref['offset'],ref['length']
        if type(at) is not int or type(size) is not int or at<8 or not 0<size<=max_size:
            raise ValueError('Invalid pitch sidecar extent')
        locations=[Path(score_path).parent]
        if source.get('directory'):
            old=Path(source['directory'])
            if old.is_absolute() and old not in locations:
                locations.append(old)
        file=next((d/name for d in locations if (d/name).is_file()),None)
        if file is None:
            raise FileNotFoundError(f'Place {name} next to the QQ score')
        with file.open('rb') as f:
            if f.read(8)!=b'QQPITCH1':raise ValueError('Invalid pitch sidecar header')
            f.seek(at)
            blob=f.read(size)
        if len(blob)!=size:raise ValueError('Truncated pitch sidecar')
    if len(blob)>max_size:raise ValueError('Oversized pitch block')
    return blob


def query(score,path,request):
    source=score.get('pitch_native',{})
    if source.get('format') not in ('prism-f32le-tiles-1','qq-f32le-tiles-1'):
        raise ValueError('This score predates native float capture or has no pitch matrix')
    rows,cols=source['rows'],source['columns']
    row,first,count=request.get('row',0),request.get('first_frame',0),request.get('count',128)
    if any(type(v) is not int for v in (row,first,count)) or not (0<=row<rows and 0<=first<cols and 1<=count<=4096):
        raise ValueError('Invalid pitch row or frame range')
    to=min(cols,first+count)
    values=[]
    words=[]
    for tile in source['tiles']:
        a,n=tile['first'],tile['columns']
        if a>=to or a+n<=first:
            continue
        if not (type(a) is int and type(n) is int and 0<n<=FRAMES_PER_TILE and 0<=a<a+n<=cols
                and 0<rows<=512 and max(a,first)==first+len(values)):
            raise ValueError('Inconsistent pitch tile index')
        expected=rows*n*4
        if 'float_data_raw' in tile:
            raw=read_bytes(tile['float_data_raw'],path,source,expected)
        else:
            compressed=read_bytes(tile['float_data'],path,source,expected+1024)
            decoder=zlib.decompressobj()
            raw=decoder.decompress(compressed,expected+1)
            if not decoder.eof or decoder.unused_data:
                raise ValueError('Invalid compressed pitch block')
        if len(raw)!=expected or _sha(raw)!=tile['sha256']:
            raise ValueError('Pitch tile did not match the original float32 values')
        begin=row*n+max(first-a,0)
        length=min(to,a+n)-max(first,a)
        segment=memoryview(raw)[4*begin:4*(begin+length)]
        words.extend(segment[k:k+4].hex() for k in range(0,len(segment),4))
        values.extend(np.frombuffer(segment,dtype='<f4').tolist())
    if len(values)!=to-first:raise ValueError('Incomplete pitch tile range')
    # JSON has no NaN/Inf literals. The exact IEEE-754 words are returned for
    # every cell, including unusual floating-point payloads from the original.
    legacy=(source['format']=='prism-f32le-tiles-1' and source.get('dtype')=='<f4' and rows==ROWS
            and source.get('profile') in ('ac piano','guitar dist')
            and 'first_midi' not in source and 'frame_seconds' not in source)
    first_midi=21 if legacy else source.get('first_midi')
    return {'source_sha256':source['sha256'],'row':row,'midi':None if first_midi is None else first_midi+row,
            'first_frame':first,'frame_seconds':FRAME_SECONDS if legacy else source.get('frame_seconds'),
            'values':[v if math.isfinite(v) else None for v in values],'float32_le_hex':words}
