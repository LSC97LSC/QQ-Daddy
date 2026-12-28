"""Cross-platform layout tests. Does not call codesign or substitute for a Mac install."""
from pathlib import Path
import os
import sys
from unittest.mock import patch
import plistlib
import json
import tempfile
import split_components as sc


def test_layout(temp,arch):
    work=temp/arch/'install'
    res=work/'payload'/sc.RES
    rows=['Models/MSST/catalog.json','Models/Pitch/concert-notes.onnx',
          'Models/DrumSep5/drumsep.onnx','Models/DrumSep6/drumsep.onnx',
          'Models/Song/htdemucs_6s.yaml','Models/Song/BS-Rofo-SW-X.ckpt',
          'Models/Song/mel_band_roformer_karaoke_x.ckpt',
          'Stem Engine/lib/python3.11/site-packages/torch/model.py',
          'Stem Engine/bin/python3','Stem Engine/qq_stem_worker.py',
          'Manuals/用户使用说明书.html']
    for rel in rows:
        p=res/rel
        p.parent.mkdir(exist_ok=True,parents=True)
        p.write_bytes(rel.encode())
    (res.parent/'Info.plist').write_bytes(plistlib.dumps(dict(CFBundleShortVersionString='1.5.19')))
    pkg=work/('QQ-Daddy-1.5.19-macOS-'+arch+'-personal.pkg')
    receipts={}
    def command(*args):
        if 'codesign' in args[0]:
            return
        if '--analyze' in args:
            args[-1].write_bytes(plistlib.dumps([]))
            return
        source=args[args.index('--root')+1]
        names=[p.relative_to(source).as_posix() for p in source.rglob('*') if p.is_file()]
        if args[-1]==pkg:
            assert (res/'external-stems.list').is_file()
            assert (res/'Models/MSST/catalog.json').exists()
            assert (res/'Stem Engine/bin/python3').exists()
            assert not (res/'Stem Engine/qq_stem_worker.py').exists()
            assert not (res/'Models/DrumSep5/drumsep.onnx').exists()
            names.extend(['QQ Daddy CLI','QQ Daddy.vst3','QQ Daddy.component'])
        receipts[args[-1]]='\n'.join(names)
        args[-1].write_bytes(receipts[args[-1]].encode())
    with patch.dict(os.environ,RUNNER_TEMP=str(temp)),patch.object(sc,'run',command),patch.object(sc.subprocess,'check_output',side_effect=lambda args,**kwargs: receipts[args[-1]]):
        sc.build(work,pkg,arch)
    assert len(json.loads(pkg.with_suffix('.stems.json').read_bytes())['components'])==7
    assert all((res/p).read_bytes()==p.encode() for p in rows)


if __name__=='__main__':
    with tempfile.TemporaryDirectory(dir=sys.argv[1]) as work:
        for cpu in ['arm64','x86_64']:
            test_layout(Path(work).resolve(),cpu)
    print('Synthetic file layout only. Mac toolchain, launch and trust checks remain outstanding.')
