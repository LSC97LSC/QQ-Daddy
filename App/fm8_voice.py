"""Local NI FM8 adapter. Read a voice, not its file label. Never ship an NI bank."""
import hashlib
import struct
from plugin_state import make_preset,parse_preset

CID='5653544E696638666D38000000000000'
LIMIT=4*1024*1024


def check(ok):
    if not ok:
        raise ValueError('Unsupported FM8 voice or state layout')


def uint(b,i,n=4):
    check(0<=i and i+n<=len(b))
    return int.from_bytes(b[i:i+n],'little')


def unpack(data):
    at=data.find(b'DSINt')
    check(at>=0)
    size,n=uint(data,at+117),uint(data,at+121)
    start=at+125
    check(0<size<=LIMIT and 0<n<=LIMIT and start+n<=len(data))
    raw=memoryview(data)[start:start+n]
    result=bytearray()
    p=0
    while p<n:
        control=raw[p]
        p+=1
        if control<32:
            check(p+control+1<=n)
            result.extend(raw[p:p+control+1])
            p+=control+1
        else:
            length=control>>5
            check(p+(length==7)<n)
            if length==7:
                length+=raw[p]
                p+=1
            distance=((control&31)<<8)+raw[p]+1
            p+=1
            check(distance<=len(result))
            for _ in range(length+2):
                result.append(result[-distance])
        check(len(result)<=size)
    check(len(result)==size)
    return bytes(result),at,n


def identify(body):
    check(body.startswith(b'E8MF'))
    n=uint(body,12)
    check(0<n<=320 and 16+n<=len(body))
    return body[16:16+n].decode('utf8').rstrip('\x00'),hashlib.sha256(body).hexdigest()


def voice(data,instance=False):
    raw,_,_=unpack(data)
    off=204 if instance else 188
    if instance:check(raw[off-4:off]==b'tsrp')
    n=uint(raw,off-(12 if instance else 8),8)
    check(16<n<=len(raw)-off)
    body=raw[off:off+n]
    identify(body)
    return body


def adapt(source,initial):
    identity,chunks=parse_preset(initial)
    check(identity==CID)
    data=chunks[b'Comp']
    raw,at,n=unpack(data)
    current=voice(data,True)
    incoming=voice(source)
    check(at==921 and len(data)==uint(data,0,8))
    def replace(blob,start,old_size,content,lengths):
        result=bytearray(blob[:start]+content+blob[start+old_size:])
        for pos in lengths:
            v=uint(blob,pos,8)
            check(old_size<=v<=len(blob))
            struct.pack_into('<Q',result,pos,v+len(content)-old_size)
        return result
    body=replace(raw,204,len(current),incoming,[0,84,124,180,192])
    # Literal LZF runs avoid reliance on any particular compressor or vendor runtime.
    packed=b''.join(bytes([len(body[i:i+32])-1])+body[i:i+32] for i in range(0,len(body),32))
    result=replace(data,at+125,n,packed,[0,210,at+8,at+48,at+68])
    struct.pack_into('<II',result,at+117,len(body),len(packed))
    check(voice(result,True)==incoming)
    return make_preset(CID,{b'Comp':bytes(result),b'Cont':b''})
