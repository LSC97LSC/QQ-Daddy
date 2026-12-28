"""Extract the default routing/track properties of a scratch, empty-insert MIDI track.
This development script never copies MIDI events or source media into the shipped template.
"""
import json
import re
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'App'))
from native_events import Arrangement
from native_pool import objects
from native_document import string

def extract(path,destination):
    with Arrangement(path) as a:
        data=bytes(a.view)
        lo,base,limit=next(objects(a,data,'MMidiTrackEvent'))
        _,_,_,listing_end=a.archive.obj(base+26,limit)
        _,start_device=a.attributes(listing_end,limit,True)
        _,_,_,end_device=a.archive.obj(start_device,limit)
        begin=listing_end
        declarations={}
        headers={}
        abstract={}
        versions={}
        for match in re.finditer(rb'\xff{7}[\xff\xfe]\x00\x00\x00',data):
            p=match.start()
            try:kind,end=a.archive.typename(p+8,len(data))
            except ValueError:continue
            # After a signed -1, a typed property can resemble a class header.
            # These are mixer/chord property names inside FAttributes. Collapsing
            # repeated occurrences into class references corrupts the MIDI device.
            if kind in ('flags', 'NodePath'):
                continue
            if kind in declarations.values():
                raise ValueError('Ambiguous repeated archive declaration: '+kind)
            declarations[p]=kind
            versions[kind]=int.from_bytes(data[end-2:end],'big')
            if begin<=p<limit:
                if data[p+7]==254:abstract[p]=(kind,end)
                else:headers[p]=(kind,end+8,end+8+a.archive.uint(end,8,len(data)))
        targets={}
        refs={}
        for p,k in declarations.items():
            for m in re.finditer(re.escape((2**63+p).to_bytes(8,'big')),data[begin:limit]):
                pos=begin+m.start()
                if pos<=p:continue
                kind,b,z,_=a.archive.obj(pos,limit)
                headers[pos]=(kind,b,z)
            if k in ('MTempoTrackEvent','MSignatureTrackEvent'):
                for _,b,z in objects(a,data,k):targets[b-8]=k
        targets.update({b-8:k for k,b,z in headers.values()})
        for addr,k in targets.items():
            for m in re.finditer(re.escape(addr.to_bytes(8,'big')),data[begin:limit]):
                x=begin+m.start()
                if x<=addr or any(x<b and x+8>pos for pos,(_,b,_) in headers.items()):continue
                if k not in ('MTempoTrackEvent','MSignatureTrackEvent'):
                    raise ValueError('Unexpected shared local object '+k)
                refs[x]=(k,x+8)
        def parts(first,end):
            result=[]
            pos=first
            for x in sorted(set(headers)|set(abstract)|set(refs)):
                if x<pos or x>=end:continue
                if x>pos:result.append(data[pos:x].hex())
                if x in headers:
                    k,body,z=headers[x];result.append([k,parts(body,z)]);pos=z
                elif x in refs:
                    k,pos=refs[x];result.append(['@'+k])
                else:
                    k,pos=abstract[x];result.append([k])
            if end>pos:result.append(data[pos:end].hex())
            return result
        tree=parts(begin,limit)
        used=set()
        def visit(items):
            for item in items:
                if isinstance(item,list):
                    if not item[0].startswith('@'):used.add(item[0])
                    if len(item)>1:visit(item[1])
        visit(tree)
        out={'versions':{k:versions[k] for k in sorted(used)},'parts':tree}
        destination.write_text(json.dumps(out,separators=(',',':')),encoding='utf8')
if __name__=='__main__':
    extract(Path(sys.argv[1]),Path(sys.argv[2]))
