"""Assemble a flat distribution archive without staging a second copy of its heap.

All payloads, bills of materials and the Distribution document come from Apple's
installer tools. This writer stores the already-compressed payloads verbatim.
"""
import hashlib
import os
from pathlib import Path
import shutil
import struct
import sys
from xml.etree import ElementTree as ET
import zlib

def digest(path):
    h=hashlib.sha256()
    with path.open("rb") as stream:
        for data in iter(lambda:stream.read(1<<20), b""): h.update(data)
    return h.hexdigest()

def build(folder, output):
    toc=ET.Element("toc")
    checksum=ET.SubElement(toc,"checksum",style="sha1")
    ET.SubElement(checksum,"offset").text="0"
    ET.SubElement(checksum,"size").text="20"
    files=[]
    nodes={folder:toc}
    offset=20
    for idx,path in enumerate(sorted(folder.rglob("*")),1):
        if path.is_symlink():raise ValueError("Unexpected link in flat distribution")
        node=ET.SubElement(nodes[path.parent],"file",id=str(idx))
        ET.SubElement(node,"name").text=path.name
        ET.SubElement(node,"type").text="directory" if path.is_dir() else "file"
        ET.SubElement(node,"mode").text="0755" if path.is_dir() else "0644"
        ET.SubElement(node,"uid").text="0"
        ET.SubElement(node,"gid").text="0"
        if path.is_dir():
            nodes[path]=node
            continue
        length=path.stat().st_size
        sha=digest(path)
        data=ET.SubElement(node,"data")
        ET.SubElement(data,"offset").text=str(offset)
        ET.SubElement(data,"length").text=str(length)
        ET.SubElement(data,"size").text=str(length)
        ET.SubElement(data,"encoding",style="application/octet-stream")
        ET.SubElement(data,"archived-checksum",style="sha256").text=sha
        ET.SubElement(data,"extracted-checksum",style="sha256").text=sha
        files.append((path,length,sha))
        offset+=length
    root=ET.Element("xar");root.append(toc)
    xml=ET.tostring(root,encoding="utf-8",xml_declaration=True)
    packed=zlib.compress(xml,9)
    if shutil.disk_usage(output.parent).free < len(packed)+offset+(128<<20):
        raise OSError("Insufficient space for one final installer file")
    with output.open("xb") as out:
        out.write(struct.pack(">4sHHQQI",b"xar!",28,1,len(packed),len(xml),1))
        out.write(packed);out.write(hashlib.sha1(packed).digest())
        for path,length,expected in files:
            with path.open("rb") as source: shutil.copyfileobj(source,out,1<<20)
    with output.open("rb") as stream:
        stream.seek(28+len(packed)+20)
        for path,length,expected in files:
            h=hashlib.sha256()
            remaining=length
            while remaining:
                data=stream.read(min(1<<20,remaining))
                if not data:raise EOFError(output)
                h.update(data);remaining-=len(data)
            if h.hexdigest()!=expected:raise ValueError("Flat archive member mismatch: "+str(path))
        if stream.read(1):raise ValueError("Unexpected installer bytes")
    return len(files)
if __name__=="__main__":print(build(Path(sys.argv[1]),Path(sys.argv[2])))

