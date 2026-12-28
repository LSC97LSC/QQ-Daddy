# name=QQ Daddy MCP
# supportedDevices=QQ Daddy FL To DAW
# QQ Daddy mixer adapter 1.4.64. Uses only the assigned controller ports.
import json
import time


class MixerBridge:
    def __init__(self, app, read, write):
        self.app, self.read, self.write = app, read, write
        self.reset()

    def reset(self):
        self.session = str(int(time.time()*1000000))
        self.cache = {}

    def strip(self, index):
        if type(index) is not int or not 0<=index<64:
            raise ValueError('Invalid index')
        row=self.read(index)
        if not row:
            return dict(exists=False)
        name,value,display,identity=row
        last=self.cache.get(index)
        token=self.session+'/'+str(index)
        revision=0 if not last else last[0]
        if not last or last[1:]!=(name,value,identity):
            revision+=1
        self.cache[index]=(revision,name,value,identity)
        return dict(name=name,volume=value,display=display,revision=revision,exists=True,target=token)

    def dispatch(self,q):
        if q['action']=='hello':
            return dict(app=self.app,bridge='mixer1',active=True,capacity=64)
        if q['session']!=self.session:
            raise ValueError('Project changed')
        if q['action']=='list':
            end=min(64,q['offset']+2)
            items=[]
            for i in range(q['offset'],end):
                s=self.strip(i)
                if s['exists']:
                    items.append(dict(index=i,name=s['name'],volume=s['display']))
            return dict(channels=items,next_offset=end if end<64 else None)
        i=q['index']
        s=self.strip(i)
        if q['action']=='strip':
            return s
        if (q['action']!='fader' or q['parameter']!='volume' or not s['exists'] or not s['name']
                or not all(q[k]==s[k] for k in ('name','revision','target'))
                or not abs(s['volume']-q['before'])<=1e-6 or type(q['value']) not in (int,float)
                or not 0<=q['value']<=1):
            raise ValueError('Invalid or stale fader request')
        self.write(i,q['value'])
        return dict(requested=True)

    def receive(self,raw):
        wire=bytes(raw)
        if not 10<=len(wire)<=1810 or wire[:6]!=bytes([240,125,81,68,1,1]) or wire[-1]!=247:
            return
        try:
            q=json.loads(wire[6:-1].decode('ascii'))
            if q['host']!=self.app or not isinstance(q['id'],str) or len(q['id'])!=24:
                return
        except Exception:
            return
        try:
            result=self.dispatch(q)
            result['session']=self.session
        except Exception as exc:
            result=dict(error=str(exc)[:100])
        text=json.dumps(dict(id=q['id'],host=self.app,result=result),ensure_ascii=True)
        if len(text)>950:
            text=json.dumps(dict(id=q['id'],host=self.app,result=dict(error='Channel label too long')))
        return bytes([240,125,81,68,1,2])+text.encode('ascii')+bytes([247])


import device
import mixer
import transport


def _read(i):
    # Skip the Master and Current channels.
    if i>=mixer.trackCount()-2:
        return None
    n=i+1
    return mixer.getTrackName(n),mixer.getTrackVolume(n),str(mixer.getTrackVolume(n,1))+' dB',n


def _write(i,value):
    if transport.isRecording():
        raise ValueError('Recording')
    mixer.setTrackVolume(i+1,value)


_bridge=MixerBridge('FL Studio',_read,_write)


def OnProjectLoad(status):
    _bridge.reset()


def OnSysEx(event):
    reply=_bridge.receive(event.sysex)
    if reply:
        event.handled=True
        device.midiOutSysex(reply)
