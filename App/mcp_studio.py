"""Request-scoped Mackie Control feedback. No screen, key injection, DAW launch or automatic retries."""
import json
import secrets
import sys
import time
from threading import Condition
import daw_mcp
from native_events import need

HOSTS=('Studio One','Fender Studio Pro')
TO='QQ Daddy SO To DAW'
FROM='QQ Daddy SO From DAW'
SETUP=('Experimental Mackie Control. Use a dedicated pair. Receive From: '+TO+'. Send To: '+FROM+
       '. Windows: create these two loopMIDI ports. macOS: keep this MCP session open before starting the DAW. '
       'PN, Flip off. One host, one project, automation write off. Confirm the current bank manually. '
       'Use studio_transport or studio_channel. No project identity, no recording, no automatic retries.')
KEYS={'play':94,'stop':93,'loop':86,'record':95,'flip':50}
FLAGS={v:k for k,v in KEYS.items()}
STRIPS=('armed','solo','mute','select')
HOST_HINT='Get a fresh host_status for this host. Confirm project, dedicated ports, bank and automation write off before sending confirmed=true. Never retry an unverified send.'
BOOL={'type':'boolean'}
VALUE=dict(oneOf=[BOOL,dict(type='integer',minimum=0,maximum=16383)])

def tool(name,text,props):
    fields=dict(snapshot={'type':'string','minLength':20},confirmed={'type':'boolean','enum':[True]},**props)
    return dict(name=name,description=text+' '+HOST_HINT,
                inputSchema=dict(type='object',properties=fields,required=list(fields),additionalProperties=False),
                annotations=dict(readOnlyHint=False,destructiveHint=False,idempotentHint=False,openWorldHint=False))

TOOLS={'host_status':daw_mcp.TOOLS['host_status'],
       'studio_transport':tool('studio_transport','Set playing or loop via MCU feedback. expected and value are booleans.',
          dict(field=dict(type='string',enum=['playing','loop']),expected=BOOL,value=BOOL)),
       'studio_channel':tool('studio_channel','One current-bank strip. Match exact unique short name. Select only to true. Fader is 14-bit, stopped only.',
          dict(channel=dict(type='integer',minimum=1,maximum=8),name=dict(type='string',minLength=1,maxLength=7),
               field=dict(type='string',enum=['select','mute','solo','fader']),expected=VALUE,value=VALUE))}

def running(host):
    import cubase_instance as ci
    processes=ci._windows_processes() if sys.platform=='win32' else ci._mac_processes()
    names={'studio one':HOSTS[0],'studio pro':HOSTS[1],'fender studio pro':HOSTS[1]}
    matches=[(pid,names[base]) for pid,n in processes if (base:=n.lower().removesuffix('.exe')) in names]
    if len(matches)!=1 or matches[0][1]!=host:return None
    return matches[0][0]

class Bridge:
    def __init__(self,host):
        self.host=host
        self.changed=Condition()
        self.input=self.output=None
        self.pid=None
        self.clear()

    def clear(self):
        self.data={}
        self.stamps={}
        self.sequence={}
        self.version=0
        self.ticket=None
        self.clock=0.

    def open(self):
        import instrument_live as midi
        api=midi.backend()
        try:
            self.input=api.MidiIn()
            self.output=api.MidiOut()
            self.input.ignore_types(sysex=False,timing=True,active_sense=True)
            self.input.set_callback(self.receive)
            for port,label in [(self.input,FROM),(self.output,TO)]:
                names=midi.port_names(port)
                if sys.platform=='darwin':
                    need(label not in names,'This virtual port already exists. Close the duplicate QQ Daddy MIDI session.')
                    port.open_virtual_port(label)
                else:
                    need(names.count(label)==1,'Expected exactly one dedicated port: '+label)
                    port.open_port(names.index(label))
        except Exception:
            self.close()
            raise

    def close(self):
        for port in (self.input,self.output):
            if port is not None:
                try:
                    if port==self.input:port.cancel_callback()
                    port.close_port()
                except Exception:pass
        self.input=self.output=None
        with self.changed:self.clear()

    def receive(self,event,unused=None):
        self.feedback(event[0])

    def feedback(self,msg):
        cells={}
        if len(msg)==3:
            code,a,b=msg
            if not 0<=a<128 or not 0<=b<128:return
            if code in (128,144):
                on=code==144 and bool(b)
                if a in FLAGS:cells[FLAGS[a]]=on
                elif a<32:cells[(a%8,STRIPS[a//8])]=on
                elif 40<=a<=45:cells['mode'+str(a)]=on
            elif 224<=code<232:cells[(code-224,'fader')]=a+(b<<7)
            elif code==176 and a in (74,75):cells['digit'+str(a)]=chr(b%64+(64 if b%64<32 else 0))
        elif 8<len(msg)<=120 and list(msg[:4])==[240,0,0,102] and msg[4] in (16,20) and msg[5]==18 and msg[-1]==247:
            start=msg[6]
            if start+len(msg)-8>112:return
            for k,v in enumerate(msg[7:-1],start):
                if k<56:cells['lcd'+str(k)]=chr(v) if 32<=v<127 else ' '
        if not cells:return
        with self.changed:
            self.clock=time.monotonic()
            for key,value in cells.items():
                self.sequence[key]=self.sequence.get(key,0)+1
                self.stamps[key]=self.clock
                if self.data.get(key)!=value:
                    self.version+=1
                    self.data[key]=value
            self.changed.notify_all()

    def state(self):
        now=time.monotonic()
        def get(key):
            if now-self.stamps.get(key,-1000.)<90:return self.data.get(key)
        rows=[]
        for i in range(8):
            chars=[get('lcd'+str(j)) for j in range(7*i,7*i+7)]
            name=''.join(chars).strip() if None not in chars else ''
            rows.append(dict(channel=i+1,name=name,**{f:get((i,f)) for f in STRIPS+('fader',)}))
        assignment=(get('digit75') or '?')+(get('digit74') or '?')
        normal=assignment=='PN' and get('flip') is False and get('mode42') is True and not any(get('mode'+str(k)) for k in (40,41,43,44,45))
        transport={k:get(k) for k in KEYS}
        transport['playing']=get('play') if get('play') is not None and get('stop') is not None and get('play')!=get('stop') else None
        ready=bool(self.pid and get('record') is False and transport['playing'] is not None)
        return dict(host=self.host,pid=self.pid,ports_open=self.input is not None,setup=SETUP,
                    connected=bool(self.pid and self.clock and now-self.clock<90),transport_ready=ready,
                    assignment=assignment,normal_pan=normal,channels=rows,transport=transport,
                    project_verified=False,source='mcu_feedback',feedback_age_ms=round((now-self.clock)*1000) if self.clock else None)

    def status(self):
        pid=running(self.host)
        with self.changed:
            if pid!=self.pid:
                if self.pid is not None or pid is None:self.clear()
                self.pid=pid
            result=self.state()
            self.ticket=None
            if result['transport_ready']:
                token=secrets.token_hex(16)
                self.ticket=(token,self.version,time.monotonic())
                result.update(snapshot=token,valid_seconds=10)
            if not pid:result['reason']='Need exactly one matching host. No project selected by QQ Daddy.'
            elif not result['transport_ready']:result['reason']='Waiting for fresh transport and record-off feedback.'
            return result

    def write(self,name,args):
        fields=TOOLS[name]['inputSchema']['properties']
        need(set(args)==set(fields) and args.get('confirmed') is True,'Supply exact fields and confirm isolated project, bank and automation write off')
        field=args['field']
        need(field in fields['field']['enum'],'Unsupported MCU action')
        old,new=args['expected'],args['value']
        if field=='fader':need(all(type(v) is int and 0<=v<=16383 for v in (old,new)),'Expected two 14-bit integers')
        else:need(type(old) is bool and type(new) is bool,'Expected two booleans')
        pid=running(self.host)
        with self.changed:
            ticket=self.ticket
            self.ticket=None
            need(pid and pid==self.pid and ticket and ticket[:2]==(args['snapshot'],self.version) and
                 time.monotonic()-ticket[2]<=10,'Stale session or changed feedback. Read host_status again.')
            status=self.state()
            need(status['transport_ready'],'Missing feedback or recording active')
            channel=name=='studio_channel'
            if channel:
                number=args['channel']
                need(type(number) is int and 1<=number<=8,'Channel must be 1..8')
                ix=number-1
                key=(ix,field)
                label=args['name']
                def bound(view):
                    return (view['normal_pan'] and label and view['channels'][ix]['name']==label and
                            sum(c['name']==label for c in view['channels'])==1)
                need(bound(status),'Short name not unique, stale or wrong bank. Require PN mode with Flip off.')
                need(status['channels'][ix]['armed'] is False,'Strip armed or arm state not reported')
                need(field!='select' or new,'Only selection is supported')
                need(field!='fader' or status['transport']['playing'] is False,'Stop the transport before writing a fader')
                current=status['channels'][ix][field]
                address=104+ix if field=='fader' else 8*STRIPS.index(field)+ix
            else:
                key=('play' if new else 'stop') if field=='playing' else field
                current=status['transport'][field]
                address=KEYS[key]
            need(current==old,'Current value does not match the expected value')
            if current==new:return dict(sent=False,unchanged=True,verified=True,value=current)
            last=self.sequence.get(key,0)
            try:
                try:
                    self.output.send_message([144,address,127])
                    if field=='fader':self.output.send_message([224+ix,new&127,new>>7])
                finally:self.output.send_message([144,address,0])
            except Exception as exc:
                self.clear()
                raise ValueError('MCU send may be partial. Check manually. Do not retry automatically.') from exc
            deadline=time.monotonic()+1.6
            ok=False
            while True:
                view=self.state()
                if not view['transport_ready'] and self.data.get('record'):break
                if channel and not bound(view):break
                value=view['channels'][ix][field] if channel else view['transport'][field]
                if self.sequence.get(key,0)>last and value==new and view['transport_ready']:
                    ok=True
                    break
                left=deadline-time.monotonic()
                if left<=0:break
                self.changed.wait(left)
        if not ok or running(self.host)!=pid:
            with self.changed:self.clear()
            raise ValueError('Sent once. Feedback unverified or host changed. Check the DAW and refresh status. Do not resend.')
        return dict(host=self.host,field=field,value=value,sent=True,verified=True,source='mcu_feedback',
                    project_verified=False,audio_verified=False)

bridge=None
def shutdown():
    global bridge
    if bridge:bridge.close()
    bridge=None

def response(host,request):
    global bridge
    tool=request['params']['name']
    args=request['params']['arguments']
    try:
        if tool=='host_status':
            need(not args,'host_status takes host only')
            if bridge and bridge.host!=host:shutdown()
            if not bridge:
                b=Bridge(host)
                try:b.open()
                except Exception as exc:
                    data=dict(host=host,setup=SETUP,connected=False,ports_open=False,reason=str(exc))
                else:bridge=b
            if bridge:data=bridge.status()
        else:
            need(bridge and bridge.host==host,'Read host_status in this same MCP process first')
            data=bridge.write(tool,args)
        result=dict(content=[dict(type='text',text=json.dumps(data,ensure_ascii=False))],structuredContent=data)
    except Exception as exc:result=dict(isError=True,content=[dict(type='text',text=str(exc))])
    return dict(jsonrpc='2.0',id=request['id'],result=result)
