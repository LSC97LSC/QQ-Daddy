"""Select the exact Ventura-compatible wheels and exercise them before staging."""
import argparse
import json
from pathlib import Path
import platform
import re
import sys


def requirements(arch, edition):
    urls = json.loads(Path(__file__).with_name('ventura-wheels.json').read_bytes())
    keys = ['numpy-' + arch, 'tkinterdnd2']
    if edition == 'full':
        keys.append('scipy-' + arch)
    for key in keys:
        url = urls[key]
        name = key.split('-')[0]
        if not re.fullmatch(r'https://files\.pythonhosted\.org/packages/[\da-f/]+/'
                            + name + r'-[\w.-]+\.whl#sha256=[0-9a-f]{64}', url):
            raise ValueError('Invalid wheel pin: ' + key)
        if name != 'tkinterdnd2' and not url.split('#')[0].endswith('_' + arch + '.whl'):
            raise ValueError('Unexpected wheel architecture: ' + key)
        yield name + ' @ ' + url


def smoke(arch, edition):
    from importlib.metadata import version
    from tkinterdnd2 import DND_FILES, TkinterDnD
    import numpy as np
    import onnxruntime as ort
    for entry in requirements(arch, edition):
        name, url = entry.split(' @ ')
        if version(name) != url.split('/')[-1].split('-')[1]:
            raise RuntimeError('Installed wheel version mismatch: ' + name)
    if 'CPUExecutionProvider' not in ort.get_available_providers():
        raise RuntimeError('No ONNX CPU provider')
    if not np.allclose(np.linalg.solve([[2., 0.], [0., 4.]], [4., 4.]), [2., 1.]):
        raise RuntimeError('NumPy linear algebra check failed')
    if edition == 'full':
        from scipy.signal import resample_poly
        signal = resample_poly(np.ones(512), 2, 3)
        if len(signal) != 342 or not np.isfinite(signal).all() or abs(signal.mean() - 1) > .01:
            raise RuntimeError('SciPy resampling check failed')
    root = TkinterDnD.Tk()
    try:
        root.withdraw()
        root.drop_target_register(DND_FILES)
        print('Tk drag and drop', root.tk.call('package', 'require', 'tkdnd'), arch, edition)
        # Match the GUI: the Cocoa backend implements registration and drop
        # handling but not explicit unregister. Tk destroys the target below.
        root.dnd_bind('<<Drop>>', lambda event: 'copy')
        if not root.tk.call('bind', root._w, '<<Drop>>'):
            raise RuntimeError('Drop handler registration failed')
    finally:
        root.destroy()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=['requirements', 'smoke'])
    parser.add_argument('arch', choices=['arm64', 'x86_64'])
    parser.add_argument('edition', choices=['full', 'lite'])
    args = parser.parse_args()
    if (sys.platform != 'darwin' or sys.version_info[:2] != (3, 11)
            or platform.machine() != args.arch):
        parser.error('Expected the packaged CPython 3.11 for ' + args.arch)
    if args.mode == 'requirements':
        print(*requirements(args.arch, args.edition), sep='\n')
    else:
        smoke(args.arch, args.edition)
