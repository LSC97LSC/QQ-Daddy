import os
import sys
import argparse
from pathlib import Path
from PyInstaller.config import CONF
from PyInstaller.utils.hooks import collect_all, copy_metadata

root=Path(SPECPATH).parent
app=root/'App'
options=argparse.ArgumentParser()
options.add_argument('--lite',action='store_true')
lite=options.parse_args().lite
prism=app/'prism'
audio_runtime=Path(os.environ['QQ_DADDY_AUDIO_RUNTIME']).resolve(strict=True)
sys.path.insert(0,str(audio_runtime))
midi_runtime=Path(os.environ['QQ_DADDY_MIDI_RUNTIME']).resolve(strict=True)
instrument_host=Path(os.environ['QQ_DADDY_INSTRUMENT_HOST']).resolve(strict=True)
sys.path.insert(0,str(midi_runtime))
datas=[(str(app/'templates'),'templates'),(str(app/'assets/qq-ai-daddy.ico'),'assets'),(str(app/'assets/qq-ai-daddy.png'),'assets'),
       (str(root/'packaging/legacy-1.4.11-files.json'),'.')]
if not lite:
    datas.append((str(app/'Models'/'MSST'),'Models/MSST'))
datas.extend([(str(app/'logicx/data'),'logicx/data'),(str(app/'daw2logic/fixtures'),'daw2logic/fixtures'),(str(app/'Logic-THIRD-PARTY.txt'),'.')])
datas.append((str(app/'instrument_host/QQ_Daddy_Remote.js'),'instrument_host'))
datas.append((str(app/'instrument_host/LoginBackground.vbs'),'instrument_host'))
datas.append((str(app/'instrument_host/Steinberg-MIT.txt'),'instrument_host'))
datas.append((str(app/'aaf2/LICENSE.txt'),'aaf2'))
datas.append((str(app/'ptxformatwriter/LICENSE.txt'),'ptxformatwriter'))
datas+=copy_metadata('python-rtmidi')
datas+=copy_metadata('tkinterdnd2')
binaries=[(str(f),'onnxruntime/capi') for f in (audio_runtime/'onnxruntime/capi').glob('*.dll')]
if not binaries:
    raise ValueError('Missing ONNX Runtime audio backend DLLs')
binaries.append((str(instrument_host),'instrument_host'))
if sys.platform=='win32':
    guard=Path(os.environ.get('QQ_DADDY_MIXDOWN_GUARD',instrument_host.with_name('QQDaddyMixdownGuard.exe')))
    binaries.append((str(guard.resolve(strict=True)),'instrument_host'))
    display_host=Path(os.environ.get('QQ_DADDY_DISPLAY_HOST',instrument_host.with_name('QQDaddyDisplay.exe')))
    binaries.append((str(display_host.resolve(strict=True)),'instrument_host'))
datas += [(str(audio_runtime/'onnxruntime'/name),'onnxruntime') for name in ('LICENSE','ThirdPartyNotices.txt')]
datas += copy_metadata('onnxruntime-directml') + copy_metadata('soxr')
imports=['onnxruntime.capi.onnxruntime_pybind11_state','soxr.soxr_ext',
         'prism_reference','archive.prism_archive','edit.archive_notes','prism_read','pitch_capture']
for package in ('cbor2','zstandard'):
    data,bins,names=collect_all(package)
    datas+=data
    binaries+=bins
    imports+=names
excluded=['frida']
if lite:
    excluded+=['drum_ui','drum_stems','song_stems','stem_catalog','stem_io','msst_assets','msst_inference',
               'vocal_trio','qq_bandit','qq_stem_worker','drum_project','torch','demucs','torchaudio']
entry='qq_daddy_lite.py' if lite else 'qq_ai_daddy.py'
a=Analysis([str(app/entry)],pathex=[str(app),str(prism),str(audio_runtime),str(midi_runtime)],binaries=binaries,
           datas=datas,hiddenimports=imports,excludes=excluded,noarchive=False)
sys.path.insert(0, SPECPATH)
from tkdnd_package import collect_safe_indexes
a.datas=collect_safe_indexes(a.datas, CONF['workpath'])
# Both executables go through app.py, including CLI --check-runtime.
# PyInstaller can silently exclude tkinter when its isolated interpreter cannot initialize Tcl.
if 'tkinter' not in {entry[0] for entry in a.pure} or not any(Path(entry[0]).name.lower()=='_tkinter.pyd' for entry in a.binaries):
    raise RuntimeError('Missing tkinter in Windows payload. Check the build interpreter and Tcl/Tk runtime.')
pyz=PYZ(a.pure)
def product(name,console,resource):
    version=str(root/'packaging'/resource)
    if lite:
        from PyInstaller.utils.win32 import versioninfo as vi
        sys.path.insert(0,str(app))
        from product_edition import LITE
        number=tuple(map(int,LITE.version.split('.')))+(0,)
        fields={'CompanyName':'Qing Audio','ProductName':LITE.name,'FileDescription':LITE.name+(' CLI' if console else ''),
                'InternalName':name,'OriginalFilename':name+'.exe','FileVersion':LITE.version,'ProductVersion':LITE.version}
        version=vi.VSVersionInfo(ffi=vi.FixedFileInfo(filevers=number,prodvers=number,fileType=1),
            kids=[vi.StringFileInfo([vi.StringTable('080404B0',[vi.StringStruct(k,v) for k,v in fields.items()])]),
                  vi.VarFileInfo([vi.VarStruct('Translation',[2052,1200])])])
    return EXE(pyz,a.scripts,[],exclude_binaries=True,name=name,console=console,upx=False,
               icon=str(app/'assets/qq-ai-daddy.ico'),version=version)
product_name='QQ Daddy Lite' if lite else 'QQ Daddy'
gui=product(product_name,False,'gui-version.txt')
cli=product('QQ Daddy CLI',True,'cli-version.txt')
coll=COLLECT(gui,cli,a.binaries,a.datas,strip=False,upx=False,name=product_name)
