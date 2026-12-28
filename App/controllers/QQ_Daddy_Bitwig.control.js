loadAPI(16)
host.defineController("Qing Audio", "QQ Daddy MCP", "1.5.19", "b94fd251-21f6-487c-8d00-174cc526d36c", "Qing Audio")
host.defineMidiPorts(1,1)
var app="Bitwig Studio", bank, serial, last={}, project, recording
function reset() { serial=String(Date.now())+"-"+Math.floor(Math.random()*10000000); last={} }
function init() {
    reset()
    bank=host.createTrackBank(64,0,0)
    recording=host.createTransport().isArrangerRecordEnabled()
    recording.markInterested()
    project=host.getProject().name()
    project.addValueObserver(function(){reset()})
    for (var i=0;i<64;i++) {
        var t=bank.getItemAt(i)
        t.exists().markInterested()
        t.name().markInterested()
        t.volume().markInterested()
        t.volume().displayedValue().markInterested()
        t.name().addValueObserver(function(){reset()})
    }
    host.getMidiInPort(0).setSysexCallback(receive)
}
function strip(i) {
    if (!(i>=0 && i<64 && i===Math.floor(i))) throw Error('Invalid mixer channel')
    var t=bank.getItemAt(i)
    if (!t.exists().get()) return {exists:false}
    var name=t.name().get(), value=t.volume().get()
    var r=last[i] || {revision:0}
    if (r.name!==name || r.volume!==value) r.revision++
    r.name=name; r.volume=value; r.target=serial+'/'+i; r.exists=true
    r.display=t.volume().displayedValue().get()
    last[i]=r
    return r
}
function execute(q) {
    if (q.action==='hello') return {bridge:'mixer1',app:app,active:true,capacity:64}
    if (q.session!==serial) throw Error('Stale project')
    if (q.action==='list') {
        var out=[], k=q.offset
        for (;k<Math.min(64,q.offset+2);k++) {
            var c=strip(k)
            if (c.exists) out.push({index:k,name:c.name,volume:c.display})
        }
        return {channels:out,next_offset:k<64?k:null}
    }
    var s=strip(q.index)
    if (q.action==='strip') return s
    if (q.action!=='fader' || !s.exists || !s.name || recording.get() ||
        q.parameter!=='volume' || s.name!==q.name || q.target!==s.target ||
        s.revision!==q.revision || typeof q.before!=='number' || Math.abs(q.before-s.volume)>0.000001 ||
        typeof q.value!=='number' || !isFinite(q.value) || q.value<0 || q.value>1)
        throw Error('Recording, changed channel or invalid fader value')
    bank.getItemAt(q.index).volume().set(q.value)
    return {requested:true}
}
function receive(raw) {
    var hex=String(raw).replace(/\s/g,'').toLowerCase(), q, data='', result
    if (!/^f07d51440101(?:[0-7][0-9a-f]){1,1800}f7$/.test(hex)) return
    for (var i=12;i<hex.length-2;i+=2) data+=String.fromCharCode(parseInt(hex.slice(i,i+2),16))
    try {
        q=JSON.parse(data)
        if (q.host!==app || !/^[a-f0-9]{24}$/.test(q.id)) return
        result=execute(q)
    } catch(e) {
        if (!q || q.host!==app) return
        result={error:String(e)}
    }
    result.session=serial
    var msg=JSON.stringify({id:q.id,host:app,result:result}).replace(/[\u007f-\uffff]/g,function(s){
        return '\\u'+('0000'+s.charCodeAt(0).toString(16)).slice(-4)
    })
    if (msg.length>950) msg=JSON.stringify({id:q.id,host:app,result:{error:'Channel label too long'}})
    var packet='f07d51440102'
    for (var j=0;j<msg.length;j++) packet+=('0'+msg.charCodeAt(j).toString(16)).slice(-2)
    host.getMidiOutPort(0).sendSysex(packet+'f7')
}
function flush() {}
function exit() {}
