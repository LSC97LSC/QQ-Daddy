# QQ Daddy mixer adapter 1.4.63. Uses only the assigned controller ports.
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


from _Framework.ControlSurface import ControlSurface


class QQDaddyMCP(ControlSurface):
    def __init__(self, c_instance):
        ControlSurface.__init__(self, c_instance)
        self._qq=MixerBridge('Ableton Live',self._qq_read,self._qq_write)

    def _qq_read(self,i):
        tracks=self.song().tracks
        if i>=len(tracks):
            return None
        track=tracks[i]
        v=track.mixer_device.volume
        return track.name,(v.value-v.min)/(v.max-v.min),str(v),track

    def _qq_write(self,i,value):
        song=self.song()
        v=song.tracks[i].mixer_device.volume
        if song.record_mode or song.session_record or not v.is_enabled or v.automation_state!=0:
            raise ValueError('Recording or automated parameter')
        v.value=v.min+value*(v.max-v.min)

    def receive_midi(self, midi_bytes):
        if midi_bytes and midi_bytes[0]==240:
            reply=self._qq.receive(midi_bytes)
            if reply:
                self._send_midi(tuple(reply))
            return
        super(QQDaddyMCP,self).receive_midi(midi_bytes)


def create_instance(c_instance):
    return QQDaddyMCP(c_instance)
