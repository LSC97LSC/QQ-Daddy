"""Offline display reply checks. No installed VST3 or desktop is needed."""
import struct
import unittest
from unittest.mock import patch
import subprocess

import numpy as np

import offline_display as display


class DisplayReplyTest(unittest.TestCase):
    def setUp(self):
        self.request = dict(at_frame=2400, stop_ms=100, preroll_frames=0, phases=display.PHASES)
        self.frame = np.zeros((48, 64, 4), dtype='uint8')
        self.frame[:22, :, :] = 255

    def packet(self, blank=()):
        raw = bytearray(b'QDR1' + struct.pack('<I', 0) + bytes(8*4800) + b'QDV1')
        for i, clock in enumerate((0, 2560, 4800, 4800)):
            raw.extend(struct.pack('<III', 64, 48, clock))
            raw.extend(bytes(self.frame.nbytes) if i in blank else self.frame.tobytes())
        return raw

    def decode(self, raw):
        return display.decode(raw, 48000, 4800, self.request)

    def test_validity_and_stale(self):
        for bad, status, count in [(range(4), 'unsupported', 0), ([], 'captured', 4), ([0], 'partial', 3)]:
            with self.subTest(status=status):
                pcm, latency, info, images = self.decode(self.packet(bad))
                self.assertEqual((pcm.shape, latency), ((4800, 2), 0))
                self.assertEqual((info['status'], len(images)), (status, count))
                self.assertEqual(info['during_to_end'], 'refresh_unverified')
                self.assertIn(info['stop_comparison'], ('unchanged_or_stale','unknown'))
                self.assertEqual([r['image_index'] for r in info['samples'] if r['valid']], list(range(count)))

    def test_clock_and_bounds(self):
        packet = self.packet()
        with self.assertRaises(ValueError):
            self.decode(packet[:-1])
        with self.assertRaises(ValueError):
            self.decode(packet+b'x')
        self.request['region'] = dict(x=48, y=0, width=32, height=32)
        with self.assertRaises(ValueError):
            self.decode(packet)
        self.request['region'] = dict(x=0, y=0, width=32, height=32)
        self.assertEqual(len(self.decode(packet)[3]), 4)
        self.request['at_frame'] = 2600
        with self.assertRaises(ValueError):
            self.decode(packet)

    @unittest.skipUnless(display.sys.platform in ('darwin','win32'), 'Native helper')
    def test_timeout_preserves_audio_request(self):
        request = bytearray(b'QDR1test')
        with patch.object(display.Path, 'is_file', return_value=True), patch.object(
                display.subprocess, 'run', side_effect=subprocess.TimeoutExpired('test', 26)):
            with self.assertRaises(subprocess.TimeoutExpired):
                display.observe('test', '0'*32, request, 48000, 4800, self.request)
        self.assertEqual(request, b'QDR1test')


if __name__ == '__main__':
    unittest.main()
