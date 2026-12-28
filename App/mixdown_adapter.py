"""Optional user-installed, mixdown-only controller on two distinct buses."""
from pathlib import Path
import json
import sys

import instrument_live as bridge

MODEL='QQ Daddy Stereo Out'
NAME='Qing Audio_'+MODEL+'.js'
PORTS=('QQ Daddy MX To DAW','QQ Daddy MX From DAW')
CFG=dict(host='Cubase',input=PORTS[0],output=PORTS[1],tx=PORTS[0],rx=PORTS[1],layout='buses')


def template():
    data=Path(getattr(sys,'_MEIPASS',Path(__file__).parent))/'instrument_host/QQ_Daddy_Remote.js'
    script=data.read_text('utf8')
    for key,value in [('__QQ_DADDY_CONFIG__',json.dumps(CFG,ensure_ascii=True)),
        ("'QQ Daddy ' + config.host",repr(MODEL)),
        ('q = JSON.parse(text)',"""q = JSON.parse(text)
        if (!q || (q.action!=='hello' && q.action!=='mixdownProbe' &&
            q.action!=='mixdownDialog' && q.action!=='mixdownSingle')) return""")]:
        if script.count(key)!=1:raise ValueError('Unexpected adapter source')
        script=script.replace(key,value)
    return script


def checked(exe=None):
    for label in bridge.HOSTS:
        file=bridge.settings_path(label)
        if file.is_file():
            other=json.loads(file.read_bytes())
            if set(PORTS).intersection(other.get(k) for k in ('input','output','tx','rx')):
                raise ValueError('Separate MX buses must not be in use by other adapters')
    relative=Path('Local/Qing Audio')/MODEL/NAME
    path=bridge.documents()/'Steinberg/Cubase/MIDI Remote/Driver Scripts'/relative
    if not path.is_file() or path.is_symlink() or path.read_text('utf8')!=template():
        raise ValueError('Missing or changed dedicated MX mapping. See Agent guide 10. No launch.')
    if exe is not None:
        roots=[exe.parent] if sys.platform=='win32' else [exe.parent.parent/'Resources',exe.parent]
        if any((r/'midiremote_factory_scripts'/relative).exists() for r in roots):
            raise ValueError('Dedicated adapter shadowed. Do not modify protected files.')
        rt=bridge.backend()
        if (bridge.port_names(rt.MidiIn()).count(PORTS[1])!=1 or
                bridge.port_names(rt.MidiOut()).count(PORTS[0])!=1):
            raise ValueError('Two distinct reserved MX buses required. No launch.')
    return dict(CFG)
