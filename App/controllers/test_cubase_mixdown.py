"""Synthetic saved CPRs, synthetic audio and a mocked foreground. Never open a host."""
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import numpy as np
import soundfile as sf

import mcp_mixdown as m
import mixdown_audio as audio
import cubase_dialog as dialog

ROOT=Path(__file__).resolve().parents[2]


def sample():
    with zipfile.ZipFile(next((ROOT/'packaging/agent-kits/full').glob('*.zip'))) as z:
        return z.read('Melody.cpr')


def set_cycle(b,left,right):
    b=bytearray(b)
    for key,v in [(b'Cycle Left',left),(b'Cycle Right',right)]:
        at=b.index(b'Time\0\0\4',b.index(key))+7
        struct.pack_into('>d',b,at,v)
    return bytes(b)


def spec(p,d):
    return dict(source=str(p),source_sha256=m.digest(p),output=str(d),bus='Stereo Out',
                state='saved',sample_rate=48000,encoding='PCM_24',realtime=False)


def run(key,**kw):
    return m.invoke('cubase_mixdown_'+key,kw)


def submit_args(r,method='operator'):
    return dict(job=r['job'],plan_sha256=r['plan_sha256'],method=method,
                checks=dict.fromkeys(m.CONFIRM,True))


class MixdownTest(unittest.TestCase):
    def setUp(self):
        m.JOBS.clear()
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir=Path(self.temp.name)
        self.cpr=self.dir/'Sample.cpr'
        self.cpr.write_bytes(set_cycle(sample(),2.678254951,3.678254951))
        self.wav=self.dir/'Review.wav'
        self.a=spec(self.cpr,self.wav)
        self.x=np.column_stack([np.sin(np.arange(48000)*.06)*.3,np.cos(np.arange(48000)*.02)*.4])
    def write(self):
        sf.write(self.wav,self.x,48000,subtype='PCM_24')
    def test_cycle(self):
        r=m.preflight(self.a)
        self.assertEqual(r['plan']['left_seconds'],2.678254951)
        self.assertEqual(r['plan']['seconds'],1)
        self.assertTrue(r['plan']['cycle']['punch_to_cycle_link'])
        self.assertFalse(r['live_project_verified'])
        self.assertFalse(r['bus_verified'])
        self.assertFalse(self.wav.exists())
        b=set_cycle(sample(),2.678254951,114.678254951)
        self.assertAlmostEqual(m.read_cycle(b)['right_seconds']-m.read_cycle(b)['left_seconds'],112)
        self.assertEqual(m.read_cycle(sample())['status'],'empty_or_inverted')
        self.assertEqual(m.read_cycle(b+b)['status'],'missing_or_ambiguous')
        self.assertEqual(m.read_cycle(set_cycle(b,12,3))['status'],'empty_or_inverted')
        self.assertEqual(m.read_cycle(set_cycle(b,float('nan'),5))['status'],'invalid_seconds')
        i=b.index(b'Period\0\0\4',b.index(b'Cycle Left'))+9
        self.assertEqual(m.read_cycle(b[:i]+struct.pack('>d',.001)+b[i+8:])['status'],'unsupported_time_domain')
    def test_live(self):
        a=dict(self.a,state='live')
        with self.assertRaises(ValueError):m.preflight(a)
        r=m.preflight(dict(a,left_seconds=0,right_seconds=1))
        self.assertEqual(r['source_of_range'],'operator_live')
        self.assertEqual(r['unsaved_changes'],'unknown')
        with self.assertRaises(ValueError):m.preflight(dict(self.a,left_seconds=0,right_seconds=1))
        with self.assertRaises(ValueError):m.preflight(dict(self.a,bus=''))
    def test_collision_and_change(self):
        self.write()
        original=m.digest(self.wav)
        r=run('preflight',**self.a)
        self.assertNotEqual(str(self.wav),r['plan']['output'])
        Path(r['plan']['output']).touch()
        with self.assertRaises(ValueError):run('submit',**submit_args(r))
        self.assertEqual(m.digest(self.wav),original)
        r=run('preflight',**self.a)
        self.cpr.write_bytes(sample())
        with self.assertRaises(ValueError):run('submit',**submit_args(r))
        with self.assertRaises(ValueError):run('preflight',**self.a)
    def test_tracking(self):
        r=run('preflight',**self.a)
        k=r['job']
        b=submit_args(r)
        with self.assertRaises(ValueError):run('submit',**dict(b,checks={}))
        with self.assertRaises(ValueError):run('submit',**dict(b,checks=dict(b['checks'],queue_collapsed=False)))
        self.assertEqual(run('submit',**b)['invocation'],'none')
        with self.assertRaises(ValueError):run('submit',**b)
        def state():return run('status',job=k)['state']
        self.assertEqual(state(),'waiting_for_file')
        self.wav.touch()
        self.assertEqual(state(),'empty')
        self.write()
        self.assertEqual(state(),'writing')
        with self.assertRaises(ValueError):run('verify',job=k,host_finished=True)
        with patch.object(m,'SETTLE',0):
            self.assertEqual(state(),'stable')
            result=run('verify',job=k,host_finished=True)
            self.assertTrue(result['file_verified'])
            self.assertFalse(result['listened'] or result['bus_verified'])
            self.assertEqual(result['frames'],48000)
            self.assertEqual(state(),'verified_file')
    def test_cancel_and_stale(self):
        r=run('preflight',**self.a)
        b=submit_args(r)
        with self.assertRaises(ValueError):run('submit',**dict(b,plan_sha256='0'*64))
        with self.assertRaises(ValueError):run('status',job='0'*32)
        run('submit',**b)
        self.write()
        orig=m.digest(self.wav)
        self.assertFalse(run('cancel',job=r['job'])['host_cancelled'])
        with self.assertRaises(ValueError):run('verify',job=r['job'],host_finished=True)
        self.assertEqual(orig,m.digest(self.wav))
        r=run('preflight',**self.a)
        m.JOBS[r['job']]['created']-=601
        with self.assertRaises(ValueError):run('submit',**submit_args(r))
    def test_foreground(self):
        with patch.object(m,'dialog',side_effect=[dict(available=True),dict(invocation='requested')]) as f:
            r=run('preflight',**self.a,inspect_dialog=True)
            a=submit_args(r,'invoke_button')
            self.assertEqual(run('submit',**a)['invocation'],'requested')
            with self.assertRaises(ValueError):run('submit',**a)
            self.assertEqual(f.call_count,2)
    def test_dialog_checks(self):
        def c(text='',value='',sel=False,kind='ControlType.Edit'):
            return dict(text=text,value=value,selected=sel,kind=kind)
        good=[c(value=str(self.wav)),c(value='Interleaved'),c('Real-Time Export','Off'),
              c(value='48 kHz'),c(value='Wave'),c(value='24 bit'),c(value='Do Nothing'),c('Stereo Out',sel=True),c('Locators',sel=True),c('Single',sel=True)]
        snap=dict(title='Export Audio Mixdown',owner='Cubase Pro - Sample.cpr',controls=good)
        self.assertIsNone(dialog.eligible(self.a,snap))
        for s in (dict(snap,title='Other'),dict(snap,owner='Cubase Pro - Other'),
                  dict(snap,controls=good+[c('Start Queue Export',kind='ControlType.Button')]),
                  dict(snap,controls=good[:-1]),dict(snap,controls=good[1:])):
            self.assertTrue(dialog.eligible(self.a,s))
    def test_wav(self):
        a=m.preflight(self.a)['plan']
        self.write()
        ref=self.dir/'Manual.wav'
        shutil.copyfile(self.wav,ref)
        self.assertTrue(audio.verify(a,str(ref))['comparison']['identical'])
        sf.write(ref,self.x*.9,48000,subtype='PCM_24')
        self.assertLess(audio.verify(a,str(ref))['comparison']['null_peak_dbfs'],-20)
        with self.assertRaises(ValueError):audio.verify(a,str(self.wav))
        for changes in (dict(sample_rate=44100),dict(encoding='FLOAT'),dict(right_seconds=8)):
            with self.assertRaises(ValueError):audio.verify(dict(a,**changes))
        self.wav.write_bytes(self.wav.read_bytes()[:-1])
        with self.assertRaises(ValueError):audio.verify(a)
        sf.write(self.wav,self.x[:,0],48000,subtype='PCM_24')
        with self.assertRaises(ValueError):audio.verify(a)
        sf.write(self.wav,self.x*0,48000,subtype='PCM_24')
        self.assertTrue(audio.verify(a)['silent'])
    def test_mp3(self):
        import imageio_ffmpeg
        self.write()
        target=self.wav.with_suffix('.mp3')
        a=dict(self.a,output=str(target),encoding='MP3_320',left_seconds=0,right_seconds=1)
        for bitrate in ('192k','320k'):
            subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),'-loglevel','error','-y','-i',self.wav,
                            '-codec:a','libmp3lame','-b:a',bitrate,target],check=True)
            if bitrate=='192k':
                with self.assertRaises(ValueError):audio.verify(a)
            else:
                self.assertEqual(audio.verify(a)['bitrate_kbps'],320)
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),'-loglevel','error','-y','-i',self.wav,
                        '-codec:a','libmp3lame','-b:a','320k','-write_xing','0',target],check=True)
        original=target.read_bytes()
        self.assertEqual(original[:3],b'ID3')
        id3_length=10+sum(x<<(7*(9-i)) for i,x in enumerate(original[6:10],6))
        tagged=audio.verify(a)
        target.write_bytes(original[id3_length:])
        self.assertEqual(tagged['frames'],audio.verify(a)['frames'])
        self.assertEqual(tagged['frames'],tagged['audio_frames']*1152)
        target.write_bytes(target.read_bytes()[:-16])
        with self.assertRaises(ValueError):audio.verify(a)
    def test_catalog(self):
        import mcp_hosts,daw_mcp
        req=dict(jsonrpc='2.0',id=1,method='tools/list')
        for cat,has in [(mcp_hosts.catalog(),True),(daw_mcp.response('Cubase',req)['result']['tools'],True),
                        (daw_mcp.response('Nuendo',req)['result']['tools'],False)]:
            self.assertEqual(len([x for x in cat if x['name'].startswith('cubase_mixdown_')]),6 if has else 0)
        self.assertEqual(len(mcp_hosts.catalog()),70)


if __name__=='__main__':
    unittest.main()

