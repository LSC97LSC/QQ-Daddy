"""Offline preview contract. Synthetic saved project, no DAW and no third-party binary."""
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import soundfile as sf
import mcp_render as render
import native_document as doc
import native_score as score
import offline_audio as audio
import preview_levels as levels
import project_api


def call(name, **values):
    return render.execute(name, values)[0]


class Preview(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.path = Path(sandbox.name)
        self.file = self.path / 'Sample.cpr'
        self.rate = 48000
        self.wav = self.path / 'Synth.wav'
        self.signal = (.25 * np.cos(np.arange(self.rate * 2) * math.tau * 440 / self.rate)).astype('float32')
        sf.write(self.wav, self.signal, self.rate, subtype='FLOAT')
        self.knots = [(0,.25), (12000,.5), (48000,1.), (96000,.25)]
        self.addCleanup(self.release)

    def release(self):
        for h in list(render._store):
            call('release_render', handle=h)

    def fixture(self, shape=0, insert=False):
        def node(kind, *parts):
            if kind == 'VolumeCurveDataNode':
                return doc.Node(kind, doc.string('') + score.domain(10, 1/self.rate)
                                + doc.pack('I', len(self.knots)), *[
                    doc.Node('VolumeCurveEvent', doc.pack('ddH', x,y,shape)) for x,y in self.knots])
            return doc.Node(kind, *parts)
        events = [dict(path=str(self.wav), start=.2, offset=.15, duration=1.5, fade_in=.08, fade_out=.13),
                  dict(path=str(self.wav), start=1.75, offset=.37, duration=.8)]
        inserts = [dict(name='Fixture', cid='1'*32)] if insert else []
        with patch.dict(doc.VERSIONS, {'VolumeCurveEvent':0}), patch.object(score, 'Node', node):
            project_api.execute(dict(op='create_project', destination=str(self.file), bpm=120,
                tracks=[dict(name='Track '+str(i), type='audio', events=events, inserts=inserts) for i in (1,2)]))
        src = call('render_sources', source=str(self.file))
        self.query = dict(source=str(self.file), source_sha256=src['source_sha256'], track_id=src['items'][0]['track_id'])
        self.other = src['items'][1]['track_id']

    def segment(self, **kw):
        a = dict(self.query, start=0, seconds=2.6, preroll=0)
        a.update(kw)
        reply = call('render_segment', **a)
        return reply, render.lookup(reply['handle'])['pcm']

    def test_event_envelope(self):
        self.fixture()
        meta, full = self.segment()
        self.assertEqual(meta['material']['linear_envelope_points'], 8)
        self.assertNotIn('levels',meta)
        np.testing.assert_array_equal(full[:,0],full[:,1])
        for start, stop, offset in ((.3,1.55,.25),(1.75,2.55,.37)):
            x = np.arange(round((stop-start)*self.rate)) + round(offset*self.rate)
            reference = self.signal[x] * np.interp(x, *zip(*self.knots))
            np.testing.assert_allclose(full[round(start*self.rate):round(stop*self.rate),0],
                                       reference, atol=3e-8)
        self.assertEqual(full[9600,0],0)
        self.assertLess(abs(full[81599,0]), .0001)
        self.assertFalse(full[81600:84000].any())
        for preroll in (0,.123):
            _, middle = self.segment(start=.42,seconds=1.45,preroll=preroll)
            np.testing.assert_array_equal(middle, full[20160:89760])

    def test_curve_and_bad_order(self):
        self.fixture(shape=1)
        with self.assertRaisesRegex(ValueError,'track-.*event 1.*curved'):
            self.segment()
        self.assertFalse(render._store)

    def test_duplicate_knot(self):
        self.knots.insert(2,self.knots[1])
        self.fixture()
        with self.assertRaisesRegex(ValueError,'unordered'):
            self.segment()

    def test_layout_and_compare(self):
        self.fixture()
        a, mono = self.segment(preview_layout='mono')
        b, stereo = self.segment(preview_layout='stereo_balance')
        np.testing.assert_allclose(mono, stereo*math.sqrt(.5),atol=1e-7)
        delta = call('compare_renders', before=a['handle'], after=b['handle'])
        self.assertAlmostEqual(delta['rms_delta_db'],3.0103,places=3)
        c, trim = self.segment(preview_layout='stereo_balance', input_trim_db=-6)
        np.testing.assert_allclose(trim, stereo*10**(-6/20),atol=1e-7)
        self.assertEqual(c['input_trim_db'],-6)
        with self.assertRaisesRegex(ValueError,'duplicate'):
            self.segment(sum_tracks=[self.query['track_id']])

    def test_static_sum(self):
        self.fixture()
        with self.assertRaisesRegex(ValueError,'arguments'):
            self.segment(post_fader={})
        with self.assertRaisesRegex(ValueError,'eight seconds'):
            self.segment(sum_tracks=[self.other],seconds=8.1,post_fader=dict(pan_law='equal_power'))
        setting = dict(pan_law='equal_power')
        a,x = self.segment(post_fader=setting)
        b,y = self.segment(post_fader=setting, sum_tracks=[self.other])
        np.testing.assert_array_equal(y,2*x)
        self.assertEqual(b['stage'],'static_post_fader_sum')
        self.assertIsNone(a['channel']['pan_law'])
        self.assertEqual(len(b['levels']['windows']),3)
        self.assertFalse(a['post_fader']['project_pan_law_verified'])
        with self.assertRaisesRegex(ValueError,'same saved source'):
            call('compare_renders',before=a['handle'],after=b['handle'])

    def test_no_silent_downmix(self):
        sf.write(self.wav, np.column_stack((self.signal,-self.signal)), 48000)
        with self.assertRaisesRegex(ValueError,'downmix'):
            audio.read_slice(self.wav,0,48000,48000,channels=1)

    def test_parameter_inspection_only(self):
        self.fixture(insert=True)
        root = audio.get_saved_channel(self.file,2,'audio')
        plugin = root.find('member[@name="InsertFolder"]/list[@name="Slot"]/item/member[@name="Plugin"]')
        plugin.find('list[@name="Audio Input Arrangement"]/item/list[@name="Type"]/item').set('value','99')
        with patch.object(audio,'get_saved_channel',return_value=root):
            with self.assertRaisesRegex(ValueError, 'Slot 0'):
                call('render_chain', **self.query, chain='saved')
            with patch.object(audio,'execute_stage',return_value=[]) as inspect:
                data = call('render_parameters', **self.query, chain='saved', slot=0)
            self.assertTrue(inspect.call_args.kwargs['inspect'])
            self.assertIsNone(data['chain'][0]['input_channels'])
            self.assertIn('partial_chain',data)
            with self.assertRaisesRegex(ValueError,'inspection only'):
                audio.execute_stage(inspect.call_args.args[0],None,[],48000,1,0,120,[])

    def test_panning(self):
        for d in [0,1.5,4.5,7.5,10]:
            for channels in (1,2):
                a,b = [levels.post(np.ones((1,channels)),{'pan':pan,'fader_db':-6},
                                   {'pan_law':'equal_power'})[0][0] for pan in (-d,d)]
                np.testing.assert_allclose(a,b[::-1],atol=1e-7)
                if channels==1:
                    self.assertAlmostEqual(float(np.dot(a,a)),10**(-.6),places=6)
                if d==10:
                    self.assertEqual(b[0],0.)

    def test_meter(self):
        self.assertIsNone(levels.measure(np.zeros((48000,2)))['combined']['integrated_lufs'])
        self.assertIsNone(levels.measure(np.ones((19199,2)))['combined']['integrated_lufs'])
        m = levels.measure(np.column_stack((self.signal,self.signal)))
        self.assertAlmostEqual(m['combined']['rms_dbfs'][0], -15.0515, places=3)
        self.assertAlmostEqual(m['combined']['sample_peak_dbfs'][1], -12.0412, places=3)
        self.assertAlmostEqual(m['combined']['integrated_lufs'], -12.7, delta=.1)


if __name__=='__main__':
    unittest.main()
