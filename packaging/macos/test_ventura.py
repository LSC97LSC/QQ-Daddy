"""Regression checks for minimum macOS, the runtime pins and private wrapper transfer."""
from hashlib import sha256
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from check_minimum import CPUS, TARGET, verify_launcher
from ventura_runtime import requirements
import universal_cache


def executable(arch, major, minor):
    header = struct.pack('<8I', 0xfeedfacf, CPUS[arch], 0, 2, 1, 24, 0, 0)
    return header + struct.pack('<6I', 0x32, 24, 1, major << 16 | minor << 8, 0, 0)


def universal(arm, intel):
    return (struct.pack('>II', 0xcafebabe, 2)
            + struct.pack('>5I', CPUS['arm64'], 0, 48, len(arm), 0)
            + struct.pack('>5I', CPUS['x86_64'], 0, 48 + len(arm), len(intel), 0)
            + arm + intel)


class Ventura(unittest.TestCase):
    def test_both_launchers(self):
        self.assertEqual(TARGET, '13.3')
        arm = executable('arm64', 13, 3)
        intel = executable('x86_64', 13, 3)
        verify_launcher(universal(arm, intel))
        for stale in (universal(arm, executable('x86_64', 14, 0)),
                      universal(executable('arm64', 14, 0), intel), arm, intel):
            with self.assertRaises(ValueError):
                verify_launcher(stale)

    def test_pinned_wheels(self):
        for arch in CPUS:
            lite = list(requirements(arch, 'lite'))
            full = list(requirements(arch, 'full'))
            self.assertEqual(len(lite), 2)
            self.assertEqual(full[:-1], lite)
            self.assertIn('scipy-1.15.3-cp311-cp311-', full[-1])
            self.assertIn('tkinterdnd2-0.4.3-', lite[1])
            for wheel in full[::2]:
                self.assertIn(arch + '.whl#sha256=', wheel)
                self.assertNotIn('macosx_14', wheel)

    def test_wrapper_resume(self):
        parts = [b'first', b'second']
        digest = [sha256(s).hexdigest() for s in parts]
        data = b''.join(parts)
        lock = dict(parts=digest, bytes=len(data), sha256=sha256(data).hexdigest())
        assets = {'pkgpart-' + h: dict(size=len(s), digest='sha256:' + h)
                  for h, s in zip(digest, parts)}
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)/'shell.zip'
            target.with_suffix('.zip.pending').write_bytes(parts[0] + b'failed')
            with patch.object(universal_cache, 'read_part', return_value=parts[1]) as read:
                universal_cache.assemble('wrapper', assets, None, record=lock, final=target)
                self.assertEqual(read.call_count, 1)
            self.assertEqual(target.read_bytes(), data)
            target.write_bytes(b'corrupt')
            with self.assertRaises(ValueError):
                universal_cache.assemble('wrapper', assets, None, record=lock, final=target)


if __name__ == '__main__':
    unittest.main()
