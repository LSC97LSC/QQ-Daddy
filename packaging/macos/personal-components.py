"""Produce Apple Installer components in an order that releases build-only model storage."""
from pathlib import Path
import hashlib
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import unquote
from xml.etree import ElementTree as ET
from flat_distribution import build as write_flat, digest

VERSION="1.5.12"
ID="com.qingaudio.qqdaddy.personal"
MANIFEST="c3ec30e8879fd115c89eb89fb96ec52359db73ce405dd14e95eefbb2eae8069a"

def run(*args):
    subprocess.run([str(arg) for arg in args],check=True)

def inspect_model(pkg, filename, checksum, work):
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        expanded=Path(tmp)/"expanded"
        run("/usr/sbin/pkgutil","--expand",pkg,expanded)
        payload=expanded/"Payload"
        members=subprocess.run(["/usr/bin/tar","-tf",payload],capture_output=True)
        matched=next((s for s in members.stdout.decode("utf8","replace").splitlines() if s.removeprefix("./")==filename),None)
        if members.returncode==0 and matched:
            h=hashlib.sha256()
            with subprocess.Popen(["/usr/bin/tar","-xOf",payload,matched],stdout=subprocess.PIPE) as reader:
                while True:
                    block=reader.stdout.read(1<<20)
                    if not block:break
                    h.update(block)
                if reader.wait()!=0:raise ValueError("Unable to read model payload")
            received=h.hexdigest()
        else:
            shutil.rmtree(expanded)
            run("/usr/sbin/pkgutil","--expand-full",pkg,expanded)
            received=digest(expanded/"Payload"/filename)
        if received!=checksum:raise ValueError("Model failed installer readback: "+filename)

def build(work, pkg, personal_cache):
    work=work.resolve()
    staging=(work/"payload").resolve()
    if work.parent.parent != Path(os.environ["RUNNER_TEMP"]).resolve() or work.name!="install":
        raise ValueError("Expected an isolated runner work directory")
    if staging.parent!=work or not (staging/"Applications/QQ Daddy.app/Contents/Info.plist").is_file():
        raise ValueError("Invalid staged application")
    packages=work/"apple-components"
    distribution=work/"flat-distribution"
    packages.mkdir();distribution.mkdir()
    models=staging/"Applications/QQ Daddy.app/Contents/Resources/Models"
    large=sorted((p for base in ("DrumSep5","DrumSep6","Song") for p in (models/base).iterdir() if p.is_file() and p.stat().st_size>=48<<20),
                 key=lambda p:p.stat().st_size,reverse=True)
    if len(large)!=5:raise ValueError("Unexpected set of base model components")
    ids={}
    model_checksums={}
    packed_cache=personal_cache/"compressed-models"
    packed_cache.mkdir(mode=0o700,exist_ok=True)
    for index, model in enumerate(large,1):
        ident=ID+".models."+str(index)
        destination="/"+model.parent.relative_to(staging).as_posix()
        output=packages/f"model-{index}.pkg"
        checksum=digest(model)
        cached=personal_cache/"objects"/checksum
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            part=Path(tmp)/model.name
            model.rename(part)
            run("/usr/bin/pkgbuild","--root",tmp,"--identifier",ident,"--version",VERSION,
                "--install-location",destination,"--ownership","recommended",output)
            inspect_model(output,model.name,checksum,work)
            # The remote draft and verified component retain the bytes. Only retire this
            # task's own hard-linked model cache object on the space-constrained runner.
            backup=packed_cache/(checksum+".pkg")
            if not backup.exists():os.link(output,backup)
            model_checksums[output.name]=checksum
            if cached.is_file() and cached.samefile(part):
                cached.unlink()
        ids[output.name]=(ident,destination)
        print("Verified native model component",index,output.stat().st_size,flush=True)
    core=packages/"core.pkg"
    choices=work/"component-settings.plist"
    run("/usr/bin/pkgbuild","--analyze","--root",staging,choices)
    settings=plistlib.loads(choices.read_bytes())
    def set_paths(rows):
        for item in rows:
            if "RootRelativeBundlePath" in item:
                item["BundleIsRelocatable"]=False
                item["BundleOverwriteAction"]="update"
            set_paths(item.get("ChildBundles",[]))
    set_paths(settings);choices.write_bytes(plistlib.dumps(settings))
    run("/usr/bin/pkgbuild","--root",staging,"--component-plist",choices,"--install-location","/",
        "--identifier",ID,"--version",VERSION,"--ownership","recommended",core)
    listing=subprocess.check_output(["/usr/sbin/pkgutil","--payload-files",core],text=True)
    for part in ("QQ Daddy.app/Contents/MacOS/QQ Daddy CLI","QQ Daddy.vst3/Contents/MacOS/QQ Daddy","QQ Daddy.component/Contents/MacOS/QQ Daddy"):
        if part not in listing:raise ValueError("Missing executable in core package: "+part)
    ids[core.name]=(ID,"/")
    # Each file in this disposable application staging tree is in a verified component.
    shutil.rmtree(staging)
    ordered=[core, *sorted(packages.glob("model-*.pkg"))]
    args=["/usr/bin/productbuild","--synthesize"]
    for item in ordered:args.extend(["--package",str(item)])
    run(*args,distribution/"Distribution")
    xml=ET.parse(distribution/"Distribution")
    refs={node.get("id"):node for node in xml.findall(".//pkg-ref") if (node.text or "").strip()}
    for name,(ident,location) in ids.items():
        if ident not in refs:raise ValueError("Missing package in distribution: "+ident)
        refs[ident].text="#"+name
    xml.write(distribution/"Distribution",encoding="utf-8",xml_declaration=True)
    for item in ordered:
        dest=distribution/item.name
        run("/usr/sbin/pkgutil","--expand",item,dest)
        info=ET.parse(dest/"PackageInfo").getroot()
        ident,location=ids[item.name]
        if (info.get("identifier")!=ident or info.get("version")!=VERSION
            or (info.get("install-location") or "/").rstrip("/")!=location.rstrip("/")):
            raise ValueError("Incorrect install location or identity for "+item.name)
        if not all((dest/name).is_file() for name in ("Bom","Payload","PackageInfo")):
            raise ValueError("Incomplete Apple component")
        if item.name in model_checksums:
            sha=model_checksums[item.name]
            compressed=packed_cache/(sha+".payload")
            if not compressed.exists():os.link(dest/"Payload",compressed)
            (packed_cache/(sha+".pkg")).unlink(missing_ok=True)
        item.unlink()
    print("Free bytes before final archive",shutil.disk_usage(work).free,flush=True)
    count=write_flat(distribution,pkg)
    rows=subprocess.check_output(["/usr/bin/xar","-tf",pkg],text=True).splitlines()
    for name in ids:
        if f"{name}/Payload" not in rows:raise ValueError("Apple xar could not read "+name)
    visible=subprocess.check_output(["/usr/sbin/installer","-showChoicesXML","-pkg",pkg,"-target","/"])
    if not isinstance(plistlib.loads(visible),list):raise ValueError("Apple Installer did not parse the choices")
    print("Apple Installer parsed the personal package;",len(ids),"components;",count,"archive files",flush=True)
    shutil.rmtree(distribution)

if __name__=="__main__":
    build(Path(sys.argv[1]),Path(sys.argv[2]),Path(sys.argv[3])/MANIFEST)
