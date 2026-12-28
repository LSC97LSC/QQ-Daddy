"""FL Studio 20 pattern notes. Layout reference: github.com/demberto/PyFLP, pyflp/pattern.py."""
from parameter_model import Index, Row

# Byte offsets inside the 24-byte FL Studio 20 piano-roll note record.
FIELDS = {'position_ticks': (0,4,0,0xffffffff), 'duration_ticks': (8,4,1,0xffffffff),
          'key': (12,2,0,131), 'fine_pitch': (16,1,0,240), 'release': (18,1,0,128),
          'pan': (20,1,0,128), 'velocity': (21,1,0,128)}


def index_flp(data):
    if len(data)<22 or data[:10]!=b'FLhd\x06\x00\x00\x00\x00\x00' or data[14:18]!=b'FLdt':
        raise ValueError('Expected a full FL Studio song project')
    if int.from_bytes(data[18:22],'little') != len(data)-22:
        raise ValueError('Incomplete FL Studio event stream')
    idx = Index()
    idx.ppq = int.from_bytes(data[12:14],'little')
    pos = 22
    pattern = None
    version = None
    while pos<len(data):
        event = data[pos]
        pos += 1
        if event<192:
            length = 1 << (event//64)
        else:
            length = 0
            for shift in range(0,35,7):
                if pos>=len(data):
                    raise ValueError('Truncated FL Studio event size')
                byte = data[pos]
                pos += 1
                length |= (byte & 127) << shift
                if byte<128:
                    break
            else:
                raise ValueError('Invalid FL Studio event size')
        end = pos+length
        if end>len(data):
            raise ValueError('Truncated FL Studio event')
        if event==199:
            version = data[pos:end].rstrip(b'\0').decode('ascii')
            if version.split('.')[0]!='20':
                raise ValueError('Pattern editing has been verified for FL Studio 20 projects')
        elif event==65:
            pattern = int.from_bytes(data[pos:end],'little')
        elif event==224 and length:
            if not version or pattern is None or length%24:
                raise ValueError('Unrecognized piano-roll note layout')
            for start in range(pos,end,24):
                channel = int.from_bytes(data[start+6:start+8],'little')
                row = idx.add(Row('note/'+str(start), 'pattern-'+str(pattern)+'/channel-'+str(channel), 'note',
                                  {'pattern':pattern,'rack_channel':channel,'ppq':idx.ppq}))
                for key,(off,width,low,high) in FIELDS.items():
                    at = start+off
                    val = int.from_bytes(data[at:at+width],'little')
                    row.values[key] = val
                    if low<=val<=high:
                        row.setters[key] = (at,at+width,('int',low,high))
        pos = end
    if version is None or idx.ppq<=0:
        raise ValueError('Missing FL Studio version or PPQ')
    return idx

