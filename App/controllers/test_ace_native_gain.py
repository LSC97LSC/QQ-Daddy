"""Offline ACE to Steinberg gain, clip boundary and shared-media regression tests."""
from pathlib import Path
import sys
import tempfile
import unittest
import numpy as np
import soundfile as sf

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ace_file import save_project
from app import transfer
from archive_reader import Archive
from convert_project import track_levels, clip_levels, check_source
from native_input import NativeInput


def fixture(levels,audio='共享素材.wav'):
    tracks=[]
    for i,(db,level) in enumerate(levels):
        name=f'Track {i}'
        fade=dict(length=.01,shape=dict(offsetX=0.,offsetY=0.))
        c=dict(uuid=f'clip{i}',name=name,path=audio,timeUnit='sec',pos=i*.1,clipDur=.05,
               clipPos=.01,enabled=i!=1,gain=level,fadeIn=fade,fadeOut=fade)
        tracks.append(dict(name=name,uuid=f'track{i}',type='audio',gain=db,pan=0.,patterns=[c]))
    return dict(tracks=tracks,tempos=[dict(position=0,bpm=120)],master=dict(gain=0),
                timeSignatures=[dict(barPos=0,numerator=4,denominator=4)])


class Levels(unittest.TestCase):
    def test_preserve_measured(self):
        self.assertEqual(track_levels(dict(gain=-33,_source_fader=7111)),(-33,0))
        for d in (-20.,-11.,0.):
            self.assertEqual(track_levels(dict(gain=d)),(d,0.))

    def test_range(self):
        for d in (-70.,-33.,-26.,-20.5,-20.,0.,.5,6.):
            gain,delta=track_levels(dict(gain=d))
            self.assertTrue(-20<=gain<=0)
            for level in (-70.,-55.,-3.25,0.,26.,30.):
                clip,db=clip_levels(dict(gain=level),delta)
                self.assertTrue(-70<=clip<=30)
                self.assertAlmostEqual(gain+clip+db,d+level)

    def test_invalid(self):
        for pair in ((-71.,0),(7.,0),(float('nan'),1.),(0.,float('inf')),(1.,31.)):
            with self.assertRaises(ValueError):
                check_source(fixture([pair]))

    def test_export(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            levels=[(-33.,0.),(-27.,27.),(-9.,9.),(-70.,-70.),(6.,30.),(-70.,-70.)]
            source=root/'test.acep'
            save_project(source,fixture(levels))
            data=np.sin(np.arange(4800)*.04)*.125
            audio=root/'共享素材.wav'
            sf.write(audio,data,48000,subtype='FLOAT')
            before=(source.read_bytes(),audio.read_bytes())
            for target in ('xml','cpr','npr'):
                report=transfer(source,root,target,lambda x:None)
                self.assertEqual(len(report['gain_adjustments']),5)
                self.assertEqual(report['native_fades'],12)
                result=(Archive(report['xml'],native_output=True) if target=='xml'
                        else NativeInput(report['project'],static_only=True))
                self.assertFalse(result.errors)
                self.assertFalse(any('片段静态增益超出' in s for s in result.warnings))
                rows=[t for t in result.tracks if t['type']=='audio']
                self.assertEqual(len(rows),len(levels))
                for i,(row,(db,clip)) in enumerate(zip(rows,levels)):
                    event=row['events'][0]
                    self.assertEqual(event['enabled'],i!=1)
                    self.assertAlmostEqual(event['start'],i*.1+.01)
                    self.assertAlmostEqual(event['offset'],.01)
                    self.assertAlmostEqual(event['fade_in']['length'],.01)
                    self.assertAlmostEqual(event['fade_out']['length'],.01)
                    raw,rate=sf.read(event['path'])
                    self.assertEqual(rate,48000)
                    self.assertEqual(len(raw),len(data))
                    np.testing.assert_allclose(raw*10**((row['gain']+event['gain'])/20),
                                               data*10**((db+clip)/20),rtol=2e-6,atol=1e-15)
                self.assertEqual(rows[3]['events'][0]['path'],rows[5]['events'][0]['path'])
                self.assertNotEqual(rows[3]['events'][0]['path'],rows[4]['events'][0]['path'])
                self.assertEqual(before,(source.read_bytes(),audio.read_bytes()))

    def test_mp3(self):
        if 'MP3' not in sf.available_formats():self.skipTest('No libsndfile MP3 encoder')
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            name='低电平.mp3'
            sf.write(root/name,np.sin(np.arange(48000)*.02)*.1,48000,format='MP3',subtype='MPEG_LAYER_III')
            source=root/'test.acep'
            save_project(source,fixture([(-28.5,0.),(-33.,0.)],name))
            report=transfer(source,root,'cpr',lambda x:None)
            result=NativeInput(report['project'],static_only=True)
            waves={t['events'][0]['path'] for t in result.tracks if t['type']=='audio'}
            self.assertEqual(len(waves),1)
            path=Path(waves.pop())
            self.assertEqual(sf.info(path).subtype,'FLOAT')
            self.assertEqual(path.suffix,'.wav')
            np.testing.assert_array_equal(sf.read(path,dtype='float32')[0],sf.read(root/name,dtype='float32')[0])


if __name__=='__main__':
    unittest.main()

