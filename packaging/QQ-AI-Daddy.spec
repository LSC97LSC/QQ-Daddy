import os
import sys
from pathlib import Path
from PyInstaller.config import CONF
from PyInstaller.utils.hooks import collect_all, copy_metadata

root=Path(SPECPATH).parent
app=root/'App'
prism=app/'prism'
audio_runtime=Path(os.environ['QQ_DADDY_AUDIO_RUNTIME']).resolve(strict=True)
sys.path.insert(0,str(audio_runtime))
midi_runtime=Path(os.environ['QQ_DADDY_MIDI_RUNTIME']).resolve(strict=True)
instrument_host=Path(os.environ['QQ_DADDY_INSTRUMENT_HOST']).resolve(strict=True)
sys.path.insert(0,str(midi_runtime))
datas=[(str(app/'templates'),'templates'),(str(app/'assets/qq-ai-daddy.ico'),'assets'),(str(app/'assets/qq-ai-daddy.png'),'assets'),
       (str(root/'packaging/legacy-1.4.11-files.json'),'.')]
datas.append((str(app/'Models'/'MSST'),'Models/MSST'))
datas.append((str(app/'instrument_host/QQ_Daddy_Remote.js'),'instrument_host'))
datas.append((str(app/'instrument_host/Steinberg-MIT.txt'),'instrument_host'))
datas+=copy_metadata('python-rtmidi')
datas+=copy_metadata('tkinterdnd2')
binaries=[(str(f),'onnxruntime/capi') for f in (audio_runtime/'onnxruntime/capi').glob('*.dll')]
if not binaries:
    raise ValueError('Missing ONNX Runtime audio backend DLLs')
binaries.append((str(instrument_host),'instrument_host'))
datas += [(str(audio_runtime/'onnxruntime'/name),'onnxruntime') for name in ('LICENSE','ThirdPartyNotices.txt')]
datas += copy_metadata('onnxruntime-directml') + copy_metadata('soxr')
imports=['onnxruntime.capi.onnxruntime_pybind11_state','soxr.soxr_ext',
         'prism_reference','archive.prism_archive','edit.archive_notes','prism_read','pitch_capture']
for package in ('cbor2','zstandard'):
    data,bins,names=collect_all(package)
    datas+=data
    binaries+=bins
    imports+=names
a=Analysis([str(app/'qq_ai_daddy.py')],pathex=[str(app),str(prism),str(audio_runtime),str(midi_runtime)],binaries=binaries,
           datas=datas,hiddenimports=imports,excludes=['frida'],noarchive=False)
sys.path.insert(0, SPECPATH)
from tkdnd_package import collect_safe_indexes
a.datas=collect_safe_indexes(a.datas, CONF['workpath'])
pyz=PYZ(a.pure)
def product(name,console,resource):
    return EXE(pyz,a.scripts,[],exclude_binaries=True,name=name,console=console,upx=False,
               icon=str(app/'assets/qq-ai-daddy.ico'),version=str(root/'packaging'/resource))
gui=product('QQ Daddy',False,'gui-version.txt')
cli=product('QQ Daddy CLI',True,'cli-version.txt')
coll=COLLECT(gui,cli,a.binaries,a.datas,strip=False,upx=False,name='QQ Daddy')
