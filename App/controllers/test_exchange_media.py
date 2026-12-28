"""Regression coverage for audio and mixed DAWproject exports. No licensed host needed."""
from pathlib import Path
import json
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch
from xml.etree import ElementTree as ET

import numpy as np
import soundfile as sf

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import migration
import migration_out as emit
import logic_import
from exchange_media import verify_exchange
from ace_file import load_project,save_project


class ExportTests(unittest.TestCase):
    def setUp(self):
        scratch=tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base=Path(scratch.name)
        self.wave=self.base/'sound.wav'
        sf.write(self.wave,np.zeros(48000),48000,subtype='PCM_24')
        self.event=dict(name='First',path=str(self.wave),start=1.,duration=.5,offset=.25)
        self.rows=[dict(name='Shared',type='audio',events=[self.event,dict(self.event,start=3.)]),
                   dict(name='Keys',type='midi',notes=[dict(start=.25,duration=.1,pitch=72,velocity=74)])]
        self.src=self.base/'new.acep'
        emit.ace(self.src,self.rows,120.)

    def make(self):
        return Path(migration.transfer(self.src,self.base,'dawproject',lambda s:None)['project'])

    def test_mixed_compressed_small_expanded_large(self):
        with patch.object(logic_import,'IMPORT_LIMIT',32000):
            p=self.make()
            self.assertLess(p.stat().st_size,logic_import.IMPORT_LIMIT)
            with zipfile.ZipFile(p) as z:
                self.assertEqual(len(z.namelist()),3)
                self.assertGreater(sum(i.file_size for i in z.infolist()),logic_import.IMPORT_LIMIT)
            with self.assertRaisesRegex(ValueError,'解压后'):
                logic_import.unpack(p,self.base,logic_import.fingerprint(p))
            r=json.loads((p.parent/'转换结果.json').read_text('utf8'))
            self.assertEqual((r['audio_events'],r['midi_notes']),(2,1))
            self.assertFalse(r['host_open_verified'])

    def test_cmp_media(self):
        p=self.base/'own.dawproject'
        emit.exchange(p,self.rows,120.)
        verify_exchange(p,self.rows,120.)
        self.rows[1]['notes'][0]['pitch']=71
        with self.assertRaisesRegex(ValueError,'数值回读'):verify_exchange(p,self.rows,120.)
        self.rows[1]['notes'][0]['pitch']=72
        sf.write(self.wave,np.ones(48000)*.1,48000,subtype='PCM_24')
        with self.assertRaisesRegex(ValueError,'WAV 内容不符'):verify_exchange(p,self.rows,120.)

    def test_gain_fade_decode(self):
        src=self.base/'tone.flac'
        sf.write(src,np.full(48000,.25),48000)
        d,_=load_project(self.src)
        a=d['tracks'][0]
        a['gain']=-9
        a['pan']=5
        for i,c in enumerate(a['patterns']):
            c['gain']=9-6*i
            c['fadeOut']['length']=.125
            c['path']=str(src)
        save_project(self.base/'mix.acep',d)
        self.src=self.base/'mix.acep'
        p=self.make()
        with zipfile.ZipFile(p) as z:
            xml=ET.fromstring(z.read('project.xml'))
            self.assertEqual(float(xml.find('Structure/Track/Channel/Pan').get('value')),.75)
            self.assertEqual(float(xml.find('Structure/Track/Channel/Volume').get('value')),1.)
            self.assertEqual(float(xml.find('.//Clip').get('fadeOutTime')),.125)
            with z.open('Audio/source-0002.wav') as f:
                self.assertAlmostEqual(sf.read(f,frames=1)[0][0],.25*10**(-6/20),places=6)

    def test_failed_check_does_not_publish_project(self):
        with patch('exchange_media.verify_exchange',side_effect=ValueError('bad')):
            with self.assertRaisesRegex(ValueError,'bad'):self.make()
        self.assertFalse(list(self.base.rglob('*.dawproject')))

    def test_clip_fades_rendered_once_on_only_the_selected_region(self):
        d,_=load_project(self.src)
        first,other=d['tracks'][0]['patterns']
        first['fadeIn']['length']=.125
        first['fadeOut']['length']=.25
        sf.write(self.wave,np.repeat(np.array([[.5,-.25]]),48000,axis=0),48000,subtype='PCM_24')
        raw=self.wave.read_bytes()
        source=self.base/'edited.acep'
        save_project(source,d)
        result=migration.transfer(source,self.base,'dawproject',lambda _:None,bake_fades=True)
        self.assertEqual(self.wave.read_bytes(),raw)
        self.assertEqual(result['dawproject_fades']['mode'],'rendered')
        self.assertEqual(len(result['dawproject_fades']['events']),1)
        with zipfile.ZipFile(result['project']) as z:
            root=ET.fromstring(z.read('project.xml'))
            a,b=root.findall('.//Clip[Warps]')
            self.assertEqual([float(a.get(key)) for key in ('fadeInTime','fadeOutTime')],[0.,0.])
            self.assertEqual([float(c.find('Warps/Warp').get('contentTime')) for c in (a,b)],[0.,.25])
            with z.open(a.find('Warps/Audio/File').get('path')) as f:data,sr=sf.read(f)
            self.assertEqual((data.shape,sr),((24000,2),48000))
            self.assertTrue(np.array_equal(data[[0,-1]],np.zeros((2,2))))
            self.assertTrue(np.all(data[6000:12001]==[.5,-.25]))
            self.assertAlmostEqual(data[3000,0],.25,places=3)
            self.assertAlmostEqual(data[17999,0],.25,places=3)
            self.assertEqual(z.read(b.find('Warps/Audio/File').get('path')),raw)
            self.assertEqual(len(root.findall('.//Note')),1)

    def test_locked_rename_retries_then_succeeds(self):
        rename=Path.rename
        attempts=[]
        def busy(p,dest):
            attempts.append(p)
            if len(attempts)==1:
                ex=PermissionError('read lock')
                ex.winerror=32
                raise ex
            return rename(p,dest)
        with patch.object(Path,'rename',busy),patch('migration.time.sleep'):
            self.assertTrue(self.make().is_file())
        self.assertEqual(len(attempts),2)

    @unittest.skipUnless(sys.platform=='win32','Windows sharing mode')
    def test_windows_lock_preserves_error(self):
        handles=[]
        def held(p,*args):
            checked=verify_exchange(p,*args)
            handles.append(p.open('rb'))
            return checked
        try:
            with patch('exchange_media.verify_exchange',held),patch('migration.time.sleep'):
                with self.assertRaisesRegex(RuntimeError,'WinError 32'):self.make()
            self.assertFalse(list(self.base.glob('QQ Daddy*/Project.dawproject')))
        finally:
            for h in handles:h.close()

if __name__=='__main__':unittest.main()
