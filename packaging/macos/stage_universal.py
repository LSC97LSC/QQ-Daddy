"""Stage only the three verified Universal downloads. Never alter an existing installation or ZIP."""
import argparse
import json
from pathlib import Path
import plistlib
import shutil
import zipfile

from universal_zip import filenames, roles, validate_split, validate_inputs
from universal_cache import inputs, here, sha


def inspect_packages(sources, receipts, version):
    shells={}
    for key,p in sources.items():
        receipt=receipts[p.name]
        if not p.is_file() or p.is_symlink() or sha(p)!=receipt['sha256']:
            raise ValueError('Unexpected Mac archive digest: '+str(p))
        with zipfile.ZipFile(p) as z:
            items=z.infolist()
            data={i.filename:[i.file_size,i.CRC,i.external_attr>>16] for i in items}
            if len(data)!=len(items) or data!=receipt['members']:
                raise ValueError('Archive members differ: '+p.name)
            bundle=roles[key]+'.app'
            base=bundle+'/Contents/'
            if not all(name.startswith(base) and '..' not in name.split('/') for name in data):
                raise ValueError('Unexpected member in '+p.name)
            info=plistlib.loads(z.read(base+'Info.plist'))
            if info['QQInstallerRole']!=key or info['CFBundleShortVersionString']!=version:
                raise ValueError('Installer identity differs: '+p.name)
            keys=[]
            for name in data:
                if name.endswith('.qqdata'):
                    if name!=base+'Resources/Data/'+Path(name).name:
                        raise ValueError('Unexpected payload location in '+p.name)
                    keys.append(Path(name).stem)
            shells[key]=dict(app=bundle,data=keys)
    validate_split(shells)
    return shells


def stage(root, dest):
    from product_edition import FULL
    validate_inputs(inputs)
    receipts=json.loads((here/'universal-test.json').read_bytes())['archives']
    if set(receipts)!=set(filenames.values()) or dest.exists():
        raise ValueError('Use the current three-archive receipt and a fresh destination')
    sources={role:root/name for role,name in filenames.items()}
    inspect_packages(sources,receipts,FULL.version)
    # No directory scans or wildcards. Never pick up combined, external or internal builds.
    dest.mkdir(parents=True,exist_ok=False)
    for role,source in sources.items():
        folder=dest/('Lite版' if role=='lite' else '完整版')/'macOS'
        folder.mkdir(parents=True,exist_ok=True)
        target=folder/source.name
        with source.open('rb') as r,target.open('xb') as w:
            shutil.copyfileobj(r,w,4<<20)
        if sha(target)!=receipts[source.name]['sha256']:
            raise ValueError('Damaged staged copy: '+str(target))
        print(role,target)


if __name__=='__main__':
    import sys
    sys.path.insert(0,str(here.parent.parent/'App'))
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('verified_archives',type=Path)
    ap.add_argument('new_delivery',type=Path)
    args=ap.parse_args()
    stage(args.verified_archives,args.new_delivery)
