"""Compare QQ Daddy's saved results with independent original Prism ARA output."""
import argparse
import base64
import csv
import hashlib
from io import BytesIO
import json
import math
from pathlib import Path
import shutil
import struct
import sys

import numpy as np
from PIL import Image

app=Path(__file__).resolve().parents[3]
sys.path[0:0]=[str(app),str(app/'prism')]
from archive.prism_archive import _Reader
from pitch_capture import alpha_plane, capture, query
from prism_read import regions
from score_document import execute as score_api
from transcription import transcribe

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def matrix(archive):
    region=next(regions(_Reader(archive).document()))[1]
    meta=region['matrices']['note']
    return meta,np.frombuffer(archive,'<f4',meta['rows']*meta['cols'],meta['offset']).reshape(meta['rows'],meta['cols'])

def expected_alpha(x):
    if not x>0:return 0
    x=min(float(x),1.)
    squared=struct.unpack('<f',struct.pack('<f',x*x))[0]
    return round(struct.unpack('<f',struct.pack('<f',squared*255))[0])

def check(args):
    inputs=args.archives.resolve();out=args.output.resolve();out.mkdir()
    report={}
    for folder in sorted(inputs.glob('prism-*')):
        if not (folder/'ara-notes.tsv').is_file():continue
        key=folder.name.removeprefix('prism-');src=(folder/'document.ara').read_bytes()
        wav=inputs/(key+'.wav');dest=out/key
        res=transcribe(dict(audio=str(wav),archive=str(folder/'document.ara'),destination=str(dest),
                        anchors=[{'beat':0,'seconds':0},{'beat':1,'seconds':.5}],native_formats=['cpr','npr']))
        f=dest/'Review.qqscore';score=json.loads(f.read_bytes());meta,ref=matrix(src)
        assert score['notes']==score['original']
        assert (dest/'Original.mid').read_bytes()==(dest/'Edited.mid').read_bytes()
        assert all(p['embedded_qq_score'] and not p['embedded_prism'] for p in res['native_projects'].values())
        assert score['pitch_native']['sha256']==sha(ref.tobytes())
        assert score['prism_defaults']=={'profile':'general','note_start':0.6000000238418579,'pitch':False,
                'midi':True,'listen_audio':True,'listen_midi':False,'audio_gain':1.,'midi_gain':1.}
        with (folder/'ara-notes.tsv').open(encoding='utf8') as table:
            notes=[n for n in csv.DictReader(table,delimiter='\t') if n['scope']=='playback_region']
        valid=[n for n in notes if math.isfinite(float(n['volume']))]
        assert len(valid)==len(score['notes'])
        for got,want in zip(score['notes'],valid):
            assert got['pitch_midi']==int(want['pitch_number'])
            assert abs(got['volume']-float(want['volume']))<1e-12
            assert abs(got['start_s']-float(want['start_s']))<1e-7
            assert abs(got['end_s']-float(want['start_s'])-float(want['note_duration_s']))<5e-7
        extras=score.get('prism_unplayable_notes',[])
        assert len(extras)==len(notes)-len(valid)
        for extra in extras:
            idx=extra['index'];bits=bytes.fromhex(extra['record_le_hex'])
            assert len(bits)==17 and src[meta['offset']+ref.nbytes+8+idx*17:meta['offset']+ref.nbytes+25+idx*17]==bits
        tile=score['pitch_native']['tiles'][0]['image']
        decoded=np.array(Image.open(BytesIO(base64.b64decode(tile['base64']))).convert('RGBA'))[::-1,:,3]
        expected=np.fromiter((expected_alpha(v) for v in ref.flat),dtype=np.uint8).reshape(ref.shape)
        assert np.array_equal(decoded,expected)
        assert np.array_equal(alpha_plane(ref),expected)
        for k in range(ref.shape[0]):
            read=score_api({'op':'score.pitch','source':str(f),'row':k,'first_frame':0,'count':4096})
            assert bytes.fromhex(''.join(read['float32_le_hex']))==ref[k].tobytes()
        report[key]={'original_public_events':len(notes),'playable_notes':len(valid),'raw_unplayable_records':len(extras),
                     'raw_sha256':sha(ref.tobytes()),'native_rows':ref.shape[0],'native_frames':ref.shape[1],
                     'exact_float32_words':ref.size,'matching_alpha_pixels':int(np.count_nonzero(decoded==expected)),
                     'default_midi_identical_bytes':True,'dest':str(f)}
    assert len(report)>=4
    base=(inputs/'prism-single-melody/document.ara').read_bytes();meta,ref=matrix(base)
    cols=17000;extended=np.tile(ref,(1,math.ceil(cols/ref.shape[1])))[:,:cols].copy()
    # Verify two adjacent detail frames (including across tile boundaries) and exact signalling NaN payloads.
    extended[41,1023]=np.float32(.20);extended[41,1024]=np.float32(.81)
    extended.view('<u4')[41,1025]=0x7f800001
    start=meta['offset'];fake=base[:start-4]+struct.pack('<i',cols)+extended.tobytes()+base[start+ref.nbytes:]
    side=out/'long';side.mkdir();moved=out/'moved';moved.mkdir()
    score=capture(fake,0,cols*.024,directory=side,final_directory=side)
    assert score['pitch_native']['columns']==cols and score['pitch_map']['columns']<=2048
    for source in side.glob('*.qqpitch'):shutil.move(str(source),str(moved/source.name))
    first=1020;count=12
    expected=extended[41,first:first+count].tobytes()
    rv=query(score,moved/'Review.qqscore',{'row':41,'first_frame':first,'count':count})
    assert bytes.fromhex(''.join(rv['float32_le_hex']))==expected and rv['values'][5] is None
    missing=False
    try:query(score,side/'Review.qqscore',{'row':41,'first_frame':first,'count':count})
    except FileNotFoundError:missing=True
    assert missing
    report['long_fixture']={'synthetic_frames':cols,'native_tiles':len(score['pitch_native']['tiles']),
             'native_raw_sha256':sha(extended.tobytes()),'moved_sidecar_exact':True,'missing_sidecar_reported':True,
             'saved_overview_frames':score['pitch_map']['columns'],'unaltered_signalling_nan_hex':rv['float32_le_hex'][5]}
    (out/'verified.json').write_text(json.dumps(report,indent=2),encoding='utf8')
    print(out/'verified.json')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('archives',type=Path);p.add_argument('output',type=Path)
    check(p.parse_args())
