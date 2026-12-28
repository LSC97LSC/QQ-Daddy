// QQ Daddy MIDI Remote adapter. Installed with exact port names for one host.
var api = require('midiremote_api_v1')
var config = __QQ_DADDY_CONFIG__
var driver = api.makeDeviceDriver('Qing Audio', 'QQ Daddy ' + config.host, 'Qing Audio')
var input = driver.mPorts.makeMidiInput('From QQ Daddy')
var output = driver.mPorts.makeMidiOutput('To QQ Daddy')
driver.makeDetectionUnit().detectPortPair(input, output)
    .expectInputNameEquals(config.input).expectOutputNameEquals(config.output)
var page = driver.mMapping.makePage('Instrument')
var channel = page.mHostAccess.mTrackSelection.mMixerChannel
var slot = channel.mInstrumentPluginSlot
var zone = slot.mParameterBankZone
var state = {track: '', plugin: '', vendor: '', epoch: 0, mapping: null}
var session = String(new Date().getTime()) + '-' + String(Math.floor(Math.random() * 10000000))
var rows = [], controls = [], pending = null
function identity() {
    if (!state.mapping) return ''
    return [session, state.epoch, channel.getRuntimeID(state.mapping), slot.getRuntimeID(state.mapping)].join('/')
}
page.mOnActivate = function(d, m) {state.mapping = m; state.epoch++; generation++; active=true
    if (direct) { try {direct.activate(m)} catch(e) {directError=String(e)} }
}
page.mOnDeactivate = function(d,m) {
    if (direct && !directError) {try {direct.deactivate(m)} catch(e) {directError=String(e)}}
    state.mapping=null; state.epoch++; generation++; active=false; inflight=null; pending=null; effectPending=null
}
channel.mOnTitleChange = function(d, m, title) {state.track = title; state.epoch++}
slot.mOnChangePluginIdentity = function(d, m, name, vendor) {
    state.plugin = name; state.vendor = vendor; state.epoch++
}
function setup(index) {
    var h = zone.makeParameterValue()
    var control = driver.mSurface.makeCustomValueVariable('Parameter ' + (index + 1))
    controls.push(control)
    rows.push({index: index, name: '', group: '', value: null, display: ''})
    page.makeValueBinding(control, h)
    h.mOnTitleChange = function(d, m, group, name) {
        rows[index].group = group || ''; rows[index].name = name || ''
        state.epoch++
    }
    h.mOnProcessValueChange = function(d, m, value) {rows[index].value = value}
    h.mOnDisplayValueChange = function(d, m, display, unit) {rows[index].display = display + (unit ? ' ' + unit : '')}
}
for (var i = 0; i < 256; ++i) setup(i)
function send(d, id, result) {
    var json = JSON.stringify({id: id, host: config.host, result: result})
        .replace(/[\u007f-\uffff]/g, function(s) {return '\\u' + ('0000' + s.charCodeAt(0).toString(16)).slice(-4)})
    // Keep each SysEx below the WinMM buffer size, including localized strings.
    if (json.length>950 && id.length===24) {
        var n=Math.ceil(json.length/560)
        if (n>64) return send(d,id,{error:'Response too large'})
        for (var i=0;i<n;i++) {
            var packet=[240,125,81,68,1,3,i,n], chunk=id+json.slice(i*560,(i+1)*560)
            for (var k=0;k<chunk.length;k++) packet.push(chunk.charCodeAt(k))
            packet.push(247)
            output.sendMidi(d,packet)
        }
        return
    }
    var bytes = [240, 125, 81, 68, 1, 2]
    for (var j = 0; j < json.length; ++j) bytes.push(json.charCodeAt(j))
    bytes.push(247)
    output.sendMidi(d, bytes)
}
input.mOnSysex = function(d, data) {
    if (data.length < 9 || data.length > 2048 || data[0] !== 240 || data[1] !== 125 ||
        data[2] !== 81 || data[3] !== 68 || data[4] !== 1 || data[5] !== 1 || data[data.length-1] !== 247) return
    var text = '', q
    try {
        for (var j = 6; j < data.length-1; ++j) text += String.fromCharCode(data[j])
        q = JSON.parse(text)
        if (!q || q.host !== config.host || typeof q.id !== 'string') return
        var token = identity()
        if (q.action==='set') {checkHost(); guardAutomation()}
        if (q.action === 'get') {
            var start = q.offset || 0, result = []
            if (Math.floor(start) !== start || start < 0 || start >= rows.length) throw Error('Invalid offset')
            for (var k = start; k < Math.min(start + 8, rows.length); ++k) {
                if (rows[k].name && rows[k].value !== null) result.push(rows[k])
            }
            send(d, q.id, {target: token, track: state.track, plugin: state.plugin, vendor: state.vendor,
                parameters: result, next_offset: start + 8 < rows.length ? start + 8 : null, capacity: rows.length})
        } else if (q.action === 'set') {
            var row = rows[q.index]
            if (!token || q.target !== token || !state.plugin || !state.track || !row || !row.name ||
                q.name !== row.name || row.value === null || typeof q.before !== 'number' ||
                Math.abs(q.before - row.value) > 0.00001) throw Error('Selection or parameter changed; query again')
            if (typeof q.value !== 'number' || !isFinite(q.value) || q.value < 0 || q.value > 1) throw Error('Invalid value')
            if (pending || inflight || effectPending) throw Error('Previous change is pending')
            if (Math.abs(row.value-q.value) < 0.00001) {send(d,q.id,{verified:true,value:row.value}); return}
            pending = {id:q.id, target:token, index:q.index, requested:q.value, before:row.value, time:new Date().getTime()}
            try {controls[q.index].setProcessValue(d,q.value)} catch(ex) {pending=null; throw ex}
        } else mixerRequest(d,q)
    } catch(e) {if (q && q.id) send(d, q.id, {error:String(e)})}
}
page.mOnIdle = function(d,m) {
    effectIdle(d)
    mixerIdle(d)
    if (!pending) return
    var p = pending, value = rows[p.index].value
    if (p.target !== identity()) {pending=null; send(d,p.id,{error:'Target changed before readback'}); return}
    if (Math.abs(value-p.requested)<0.00001 || Math.abs(value-p.before)>0.00001) {
        pending=null; send(d,p.id,{verified:Math.abs(value-p.requested)<0.00001, value:value, requested:p.requested}); return
    }
    if (new Date().getTime()-p.time>1500) {pending=null; send(d,p.id,{verified:false,value:value,requested:p.requested})}
}

// QQ Daddy MCP mixer. Use the v1 surface API across hosts and probe optional helpers.
var app = api.mDefaults
var appName = app && app.getAppName ? app.getAppName() : ''
var appVersion = app && app.mAppVersion && app.mAppVersion.getVersionString ?
    app.mAppVersion.getVersionString() : ''
var mix = [], generation = 0, revision = 0, active = false, inflight = null
var remoteBank = page.mHostAccess.mMixConsole.makeMixerBankZone('QQ Daddy MCP')
remoteBank.includeAudioChannels().includeInstrumentChannels().includeGroupChannels()
    .includeFXChannels().includeSamplerChannels().setFollowVisibility(false)
var fields = {selected:'mSelected',volume:'mVolume',pan:'mPan',mute:'mMute',solo:'mSolo',
              automation_read:'mAutomationRead',automation_write:'mAutomationWrite'}
function bindValue(key, source) {
    var knob = driver.mSurface.makeCustomValueVariable('MCP ' + key)
    var item = {knob:knob,value:null,display:'',unit:'',rev:0}
    page.makeValueBinding(knob,source)
    source.mOnProcessValueChange = function(d,m,v) {
        item.value=v; item.rev=++revision
    }
    source.mOnDisplayValueChange = function(d,m,display,unit) {
        item.display=String(display); item.unit=unit || ''
    }
    return item
}
function addStrip(i) {
    var ch = remoteBank.makeMixerBankChannel()
    var strip = {index:i, ch:ch, title:'', values:{}}
    ch.mOnTitleChange = function(d,m,title) {
        strip.title=title || ''; generation++
    }
    for (var k in fields) {
        if (fields.hasOwnProperty(k) && ch.mValue[fields[k]]) {
            strip.values[k]=bindValue(i+' '+k,ch.mValue[fields[k]])
        }
    }
    mix.push(strip)
}
for (var ix=0;ix<64;ix++) addStrip(ix)
var transport = page.mHostAccess.mTransport.mValue
var transportStrip = {index:-1,title:'Transport',ch:page.mHostAccess.mTransport,values:{
    play:bindValue('play',transport.mStart),stop:bindValue('stop',transport.mStop),
    cycle:bindValue('cycle',transport.mCycleActive)}}
var direct = null, directError = ''
try {
    if (page.mHostAccess.makeDirectAccess) direct=page.mHostAccess.makeDirectAccess(channel)
} catch (e) {directError=String(e)}
function stripToken(s) {
    if (!active || !state.mapping || !s || !s.title || !s.ch.getRuntimeID) return ''
    var rid=s.ch.getRuntimeID(state.mapping)
    return [session,generation,s.index,rid].join('/')
}
function info(s) {
    var r={index:s.index,name:s.title,target:stripToken(s),values:{}}
    for (var k in s.values) if (s.values.hasOwnProperty(k)) {
        var v=s.values[k]
        r.values[k]={value:v.value,display:v.display,unit:v.unit,revision:v.rev}
    }
    return r
}
function meta() {
    return {bridge:2,object_write:true,display_write:true,selected_id:active && state.mapping ? channel.getRuntimeID(state.mapping) : null,app:appName,version:appVersion,active:active,
        insert_slots:effects.length,plugin_manager:!!(direct && direct.mPluginManager && direct.mPluginManager.trySetSlotPlugin),capacity:mix.length,session:session,generation:generation,selected:state.track,
        direct:!!direct && !directError, detail:directError, revision:revision}
}
function checkHost() {
    if (String(appName).toLowerCase().indexOf(config.host.toLowerCase())<0 ||
        !/(^|\D)(14|15|16)\./.test(String(appVersion))) throw Error('Host identity or version not verified')
    if (!active || !state.mapping) throw Error('No active mapping')
}
function getStrip(index) {
    if (typeof index!=='number' || Math.floor(index)!==index || index< -1 || index>=mix.length) throw Error('Invalid channel')
    var s=index===-1 ? transportStrip : mix[index]
    if (!stripToken(s)) throw Error('No channel at this index')
    return s
}
function guardAutomation() {
    var selected=channel.getRuntimeID(state.mapping)
    for (var i=0;i<mix.length;i++) if (mix[i].title && mix[i].ch.getRuntimeID(state.mapping)===selected) {
        if (mix[i].values.automation_write.value!==0) throw Error('Check automation write before editing plugins')
        return
    }
    throw Error('Selected channel is outside the mapped bank')
}
function checkWrite(q,s) {
    if (inflight || pending || effectPending) throw Error('Write in progress')
    if (stripToken(s)!==q.target || s.title!==q.name) throw Error('Channel or project changed; read again')
    var v=s.values.hasOwnProperty(q.param) && s.values[q.param]
    if (!v || v.value===null || typeof q.before!=='number' || !isFinite(q.before) ||
        Math.abs(q.before-v.value)>0.000001 || q.rev!==v.rev) throw Error('Parameter changed; read again')
    if (typeof q.value!=='number' || !isFinite(q.value) || q.value<0 || q.value>1 ||
        (q.param!=='volume' && q.param!=='pan' && q.value!==0 && q.value!==1)) throw Error('Invalid value')
    if (q.param==='stop' || q.param==='play') {
        if (q.value!==1) throw Error('Use the opposite transport command')
    }
    if (s.index!==-1 && q.param!=='automation_write' && s.values.automation_write.value>0)
        throw Error('Channel automation write is on')
    return v
}
function mixerRequest(d,q) {
    if (q.action==='hello') {send(d,q.id,meta()); return}
    checkHost()
    if (q.action==='pluginvalue') {send(d,q.id,setPluginValue(q));return}
    if (q.action==='select') {
        var strip=getStrip(q.index)
        q.param='selected';q.value=1
        if (strip.index<0) throw Error('Select a mixer channel')
        var control=checkWrite(q,strip)
        var rid=strip.ch.getRuntimeID(state.mapping)
        control.knob.setProcessValue(d,1)
        send(d,q.id,{requested:rid})
        return
    }
    if (q.action==='db') {send(d,q.id,setDisplay(q));return}
    if (q.action==='fxwrite' || q.action==='loadplugin') guardAutomation()
    if (q.action==='fxlist' || q.action==='fxread' || q.action==='fxwrite') {processFX(d,q);return}
    if (q.action==='plugins' || q.action==='loadplugin') {send(d,q.id,slotMenu(q));return}
    if (q.action==='list') {
        var start=q.offset, items=[]
        if (typeof start!=='number' || start<0 || start>=mix.length || Math.floor(start)!==start) throw Error('Invalid offset')
        for (var k=start;k<Math.min(start+8,mix.length);k++) {
            var m=mix[k]
            if (m.title) items.push({index:k,name:m.title,volume:m.values.volume.display,unit:m.values.volume.unit})
        }
        send(d,q.id,{session:session,generation:generation,channels:items,next_offset:start+8<mix.length?start+8:null})
        return
    }
    if (q.action==='inspect') {send(d,q.id,inspectSelected(q));return}
    var s=getStrip(q.index)
    if (q.action==='read') {send(d,q.id,info(s)); return}
    if (q.action!=='write') throw Error('Unknown action')
    var v=checkWrite(q,s)
    if (Math.abs(v.value-q.value)<0.000001) {send(d,q.id,{verified:true,unchanged:true,channel:info(s)});return}
    inflight={id:q.id,s:s,v:v,rev:v.rev,target:q.target,time:new Date().getTime(),value:q.value}
    try {v.knob.setProcessValue(d,q.value)} catch(e) {inflight=null; throw e}
}
function mixerIdle(d) {
    var p=inflight
    if (!p) return
    if (p.target!==stripToken(p.s)) {inflight=null; send(d,p.id,{error:'Target lost during write; inspect again'});return}
    var age=new Date().getTime()-p.time
    if (p.rev!==p.v.rev && age>=60 || age>1600) {
        inflight=null
        send(d,p.id,{verified:p.rev!==p.v.rev && Math.abs(p.v.value-p.value)<0.00001,
            requested:p.value,feedback:p.rev!==p.v.rev,channel:info(p.s)})
    }
}
// Inspect only the current object and its immediate children. Reject arbitrary runtime IDs.
function inspectSelected(q) {
    if (!direct || directError) throw Error('DirectAccess unavailable')
    var m=state.mapping, root=direct.getBaseObjectID(m)
    root=resolveObject(q)
    var count=direct.getNumberOfChildObjects(m,root)
    var obj=root
    if (q.child!==undefined) {
        if (!(q.child>=0 && q.child<count && Math.floor(q.child)===q.child)) throw Error('Invalid child')
        obj=direct.getChildObjectID(m,root,q.child)
    }
    var n=direct.getNumberOfParameters(m,obj), off=q.offset || 0, params=[], children=[]
    if (off<0 || off>100000 || Math.floor(off)!==off) throw Error('Invalid offset')
    for (var j=off;j<Math.min(off+5,n);j++) {
        var tag=direct.getParameterTagByIndex(m,obj,j)
        params.push({index:j,tag:tag,name:direct.getParameterTitle(m,obj,tag,80),
            value:direct.getParameterProcessValue(m,obj,tag),display:direct.getParameterDisplayValue(m,obj,tag),
            unit:direct.getParameterDisplayUnits(m,obj,tag)})
    }
    if (obj===root) for (var i=off;i<Math.min(off+5,count);i++) {
        var c=direct.getChildObjectID(m,root,i)
        children.push({index:i,title:direct.getObjectTitle(m,c),kind:direct.getObjectUniqueName(m,c)})
    }
    return {track:state.track,target:objectTarget(m,obj),object_id:obj,kind:direct.getObjectUniqueName(m,obj),title:direct.getObjectTitle(m,obj),
        parameters:params,children:children,parameter_count:n,child_count:obj===root?count:0}
}

// Slot viewers always refer to the selected channel. Mapping is limited to the first
// eight inserts, with direct object inspection available for further slots.
var effects=[], effectPending=null, effectEpoch=0
function makeEffect(i) {
    var viewer = channel.mInsertAndStripEffects.makeInsertEffectViewer('MCP FX '+(i+1)).accessSlotAtIndex(i)
    var e={slot:i,viewer:viewer,plugin:'',vendor:'',params:[]}
    viewer.mOnChangePluginIdentity=function(d,m,name,vendor) {
        e.plugin=name || '';e.vendor=vendor || '';effectEpoch++
    }
    function mapped(k) {
        var h=viewer.mParameterBankZone.makeParameterValue()
        var v=bindValue('FX '+i+' '+k,h)
        v.name=''; v.index=k
        h.mOnTitleChange=function(d,m,group,title) {
            v.name=title || ''; effectEpoch++
        }
        e.params.push(v)
    }
    for (var k=0;k<64;k++) mapped(k)
    effects.push(e)
}
if (channel.mInsertAndStripEffects && channel.mInsertAndStripEffects.makeInsertEffectViewer) {
    for (var fx=0;fx<8;fx++) makeEffect(fx)
}
function fxTarget(e) {
    return [identity(),generation,effectEpoch,e.slot,e.viewer.getRuntimeID(state.mapping)].join('/')
}
function fxPage(e,off) {
    var out=[]
    for (var j=off;j<Math.min(off+8,e.params.length);j++) {
        var v=e.params[j]
        if (v.name && v.value!==null) out.push({index:j,name:v.name,value:v.value,display:v.display,unit:v.unit,revision:v.rev})
    }
    return {track:state.track,slot:e.slot,plugin:e.plugin,vendor:e.vendor,target:fxTarget(e),
        parameters:out,next_offset:off+8<e.params.length?off+8:null}
}
function processFX(d,q) {
    if (!state.track) throw Error('Select a track first')
    if (q.action==='fxlist') {
        var items=[]
        for (var n=0;n<effects.length;n++) {
            var item=effects[n]
            items.push({slot:n,plugin:item.plugin,vendor:item.vendor})
        }
        send(d,q.id,{track:state.track,target:identity(),inserts:items});return
    }
    var e=effects[q.slot]
    if (!e || !e.plugin || typeof q.slot!=='number') throw Error('No effect in slot')
    if (q.action==='fxread') {send(d,q.id,fxPage(e,q.offset || 0));return}
    var v=e.params[q.index]
    if (!v || typeof q.index!=='number' || !v.name || v.name!==q.name || q.plugin!==e.plugin ||
        q.target!==fxTarget(e) || v.rev!==q.rev || typeof q.before!=='number' || v.value===null ||
        Math.abs(v.value-q.before)>0.000001) throw Error('Insert or parameter changed')
    if (typeof q.value!=='number' || !isFinite(q.value) || q.value<0 || q.value>1) throw Error('Invalid parameter')
    if (effectPending || inflight || pending) throw Error('Write pending')
    if (Math.abs(v.value-q.value)<0.000001) {send(d,q.id,{verified:true,unchanged:true});return}
    effectPending={id:q.id,owner:e,v:v,rev:v.rev,target:q.target,time:new Date().getTime(),value:q.value}
    try {v.knob.setProcessValue(d,q.value)} catch(err) {effectPending=null;throw err}
}
function effectIdle(d) {
    var p=effectPending
    if (!p) return
    if (fxTarget(p.owner)!==p.target) {effectPending=null;send(d,p.id,{error:'Effect changed during write'});return}
    var age=new Date().getTime()-p.time
    if ((p.v.rev!==p.rev && age>=60) || age>1600) {
        effectPending=null
        send(d,p.id,{verified:p.v.rev!==p.rev && Math.abs(p.v.value-p.value)<0.00001,value:p.v.value})
    }
}
function resolveObject(q) {
    if (!direct || directError || !state.track) throw Error('Select a channel with DirectAccess')
    var m=state.mapping, obj=direct.getBaseObjectID(m), path=q.path || []
    if (!(path instanceof Array) || path.length>8) throw Error('Invalid path')
    for (var j=0;j<path.length;j++) {
        var index=path[j]
        if (typeof index!=='number' || index<0 || Math.floor(index)!==index ||
            index>=direct.getNumberOfChildObjects(m,obj)) throw Error('Object path changed')
        obj=direct.getChildObjectID(m,obj,index)
    }
    return obj
}
function slotMenu(q) {
    var m=state.mapping, obj=resolveObject(q), pm=direct.mPluginManager
    if (!pm || !pm.trySetSlotPlugin) throw Error('Live plugin assignment not exposed by this DAW')
    var total=pm.getNumberOfPluginCollections(m,obj)
    var activeIndex=pm.getIndexOfActivePluginCollection(m,obj)
    if (!(activeIndex>=0 && activeIndex<total)) throw Error('Not an assignable plugin slot')
    var bank=pm.getPluginCollectionByIndex(m,obj,activeIndex), entries=bank.mEntries
    var target=[identity(),generation,effectEpoch,obj,activeIndex].join('/')
    var part=[],offset=q.offset || 0
    if (q.action==='loadplugin') {
        if (q.track!==state.track || q.target!==target || !q.uid || q.title!==direct.getObjectTitle(m,obj) ||
            direct.getNumberOfChildObjects(m,obj)!==0) throw Error('Slot changed or not empty')
        var ok=false
        for (var k=0;k<entries.length;k++) if (entries[k].mPluginUID===q.uid) ok=true
        if (!ok) throw Error('UID not in current collection')
        if (pending || inflight || effectPending) throw Error('Write pending')
        // Never suppress the host discard prompt.
        if (!pm.trySetSlotPlugin(m,obj,q.uid,false)) throw Error('Slot assignment rejected')
        return {accepted:true,track:state.track,uid:q.uid}
    }
    for (var i=offset;i<Math.min(entries.length,offset+8);i++) {
        var x=entries[i]
        if (x.mPluginUID) part.push({uid:x.mPluginUID,name:x.mPluginName || x.mName || x.mTitle || '',vendor:x.mVendor || x.mPluginVendor || ''})
    }
    return {track:state.track,title:direct.getObjectTitle(m,obj),target:target,plugins:part,
        next_offset:offset+8<entries.length?offset+8:null}
}

// Restricted display-value writes. Never forward arbitrary host paths, buttons or command IDs.
function setDisplay(q) {
    guardAutomation()
    var m=state.mapping
    if (!direct || directError || !state.track || inflight || pending || effectPending) throw Error('Mapping unavailable')
    if (q.action==='db') {
        var strip=getStrip(q.index)
        if (strip.index<0 || strip.title!==state.track || strip.title!==q.name ||
            stripToken(strip)!==q.target || strip.ch.getRuntimeID(m)!==channel.getRuntimeID(m) ||
            typeof q.db!=='number' || !isFinite(q.db) || q.db< -90 || q.db>6 ||
            q.rev!==strip.values.volume.rev || q.before!==strip.values.volume.value) throw Error('Read the selected channel again')
        var root=direct.getBaseObjectID(m)
        if (direct.getParameterDisplayUnits(m,root,1025)!=='dB' ||
            Math.abs(direct.getParameterProcessValue(m,root,1025)-q.before)>0.00001) throw Error('Volume mapping mismatch')
        direct.setParameterDisplayValue(m,root,1025,String(q.db))
        return {requested:q.db}
    }
    throw Error('Unknown display request')
}
function objectTarget(m,obj) {
    return [identity(),generation,obj,direct.getObjectUniqueName(m,obj),effectEpoch].join('/')
}
function setPluginValue(q) {
    guardAutomation()
    var m=state.mapping, obj=resolveObject(q), kind=direct.getObjectUniqueName(m,obj)
    if (inflight || pending || effectPending || !/^[0-9a-fA-F]{32}-[0-9]+$/.test(kind) ||
        q.track!==state.track || q.target!==objectTarget(m,obj) || direct.getObjectTitle(m,obj)!==q.plugin)
        throw Error('Plugin instance or channel changed')
    if (typeof q.index!=='number' || Math.floor(q.index)!==q.index || q.index<0 ||
        q.index>=direct.getNumberOfParameters(m,obj)) throw Error('Invalid plugin parameter index')
    var tag=direct.getParameterTagByIndex(m,obj,q.index)
    var v=direct.getParameterProcessValue(m,obj,tag)
    if (q.tag!==tag || !q.name || direct.getParameterTitle(m,obj,tag,80)!==q.name ||
        typeof q.before!=='number' || !isFinite(q.before) || !isFinite(v) || Math.abs(q.before-v)>0.000001 ||
        typeof q.value!=='number' || !isFinite(q.value) || q.value<0 || q.value>1)
        throw Error('Parameter or value changed. Read again')
    if (direct.getParameterEditLockState && direct.getParameterEditLockState(m,obj,tag))
        throw Error('Parameter is being edited')
    if (Math.abs(v-q.value)>0.000001) direct.setParameterProcessValue(m,obj,tag,q.value)
    return {requested:q.value,object_id:obj,tag:tag}
}
