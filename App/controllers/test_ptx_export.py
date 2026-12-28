"""Synthetic cross-format PTX tests. Run with the packaged QQ Daddy CLI path."""
import gzip
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import wave
import zlib


def check(cli,root):
    def request(op,**kwargs):
        data=json.dumps(dict(op=op,**kwargs)).encode()
        proc=subprocess.run([cli,'--project-api','-'],input=data,capture_output=True,timeout=120)
        assert proc.returncode==0,proc.stdout[-400:]+proc.stderr[-400:]
        return json.loads(proc.stdout)

    with wave.open(str(root/'take.wav'),'wb') as wav:
        wav.setparams((2,2,48000,0,'NONE','normal'))
        wav.writeframes(b'\x10\x00\xe0\xff'*96000)
    lmms=b'<lmms-project><head bpm="120"/><song><trackcontainer><track name="Stereo"><sampletco pos="96" len="48" src="take.wav"/></track></trackcontainer></song></lmms-project>'
    (root/'song.mmp').write_bytes(lmms)
    (root/'song.mmpz').write_bytes(len(lmms).to_bytes(4,'big')+zlib.compress(lmms))
    (root/'song.als').write_bytes(gzip.compress(b'<Ableton><LiveSet><Tracks><AudioTrack><ArrangerAutomation><Events><AudioClip Time="2"><CurrentEnd Value="3"/><FileRef><RelativePath Value="take.wav"/></FileRef></AudioClip></Events></ArrangerAutomation></AudioTrack></Tracks></LiveSet></Ableton>'))
    for ext in ('mmp','mmpz','als'):
        src=root/('song.'+ext)
        original=src.read_bytes()
        result=request('transfer',source=str(src),format='ptx',output_dir=str(root))['result']
        assert result['readback_verified'] and not result['host_open_verified']
        ptx=Path(result['project'])
        assert ptx.name=='Project.ptx' and (ptx.parent/'Audio Files').is_dir()
        info=request('ptx.inspect',source=str(ptx))
        assert info['ptx']['readable']==1 and not info['ptx']['skipped']
        assert info['clips'][0]['start_sample']==48000 and info['clips'][0]['length']==24000
        assert src.read_bytes()==original
        with wave.open(str(next((ptx.parent/'Audio Files').glob('*.wav'))),'rb') as wav:
            assert wav.getparams()[:4]==(2,3,48000,24000)
            assert wav.readframes(1)==b'\x00\x10\x00\x00\xe0\xff'
        print(ext,'PTX stereo OK')


if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='ptx-direct-') as folder:
        check(sys.argv[1],Path(folder))

