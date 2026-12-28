"""Decode uncounted UBJSON performance objects embedded in Studio One songs."""
import math
import struct

NUMERIC = {b'i':'>b', b'U':'>B', b'I':'>h', b'l':'>i', b'L':'>q', b'd':'>f', b'D':'>d'}


def decode(data, spans=None):
    view = memoryview(data)
    pos = 0
    tokens = 0

    def take(n):
        nonlocal pos
        if n < 0 or pos+n > len(data):
            raise ValueError('Truncated musicx data')
        result = view[pos:pos+n]
        pos += n
        return result

    def byte():
        return bytes(take(1))

    def num(kind):
        fmt = NUMERIC[kind]
        value = struct.unpack(fmt,take(struct.calcsize(fmt)))[0]
        if not math.isfinite(value):
            raise ValueError('Invalid musicx number')
        return value

    def string(kind):
        if kind not in (b'i',b'U',b'I',b'l',b'L'):
            raise ValueError('Unsupported musicx string length')
        n=num(kind)
        if not 0 <= n <= 2**20:
            raise ValueError('Invalid musicx string length')
        return bytes(take(n)).decode('utf8')

    def parse(tag, level, path=()):
        start=pos-1
        value=read(tag,level,path)
        if spans is not None and path[:1]==('events',) and len(path)<=3:
            spans[path]=(start,pos)
        return value

    def read(tag,level,path):
        nonlocal tokens
        tokens += 1
        if level>60 or tokens>1500000:
            raise ValueError('Performance exceeds structural limit')
        if tag in NUMERIC:
            return num(tag)
        if tag == b'S':
            return string(byte())
        if tag in (b'Z',b'T',b'F'):
            return {b'Z':None,b'T':True,b'F':False}[tag]
        if tag == b'C':
            return byte().decode('ascii')
        if tag == b'{':
            result={}
            while (typ:=byte()) != b'}':
                key=string(typ)
                if key in result:
                    raise ValueError('Duplicate performance attribute')
                result[key]=parse(byte(),level+1,path+(key,))
            return result
        if tag == b'[':
            items=[]
            while (typ:=byte()) != b']':
                items.append(parse(typ,level+1,path+(len(items),)))
            return items
        raise ValueError('Unknown musicx encoding')
    result=parse(byte(),0)
    if pos!=len(data) or not isinstance(result,dict):
        raise ValueError('Invalid musicx container')
    return result
