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
// MIDI Remote v1.0 cannot provide runtime IDs, DirectAccess or an idle callback.
// Detect the API surface rather than claiming a version that the host cannot report.
var runtimeIds = typeof channel.getRuntimeID === 'function' && typeof slot.getRuntimeID === 'function'
var mappedOnly = !runtimeIds && config.host === 'Cubase' &&
    !channel.getRuntimeID && !slot.getRuntimeID && !page.mHostAccess.makeDirectAccess
var writeState = null
function mappedHost() {
    if (!mappedOnly || (appName && !/^Cubase(\s|$)/i.test(appName)) ||
        (appVersion && !/^12\./.test(appVersion))) throw Error('Unexpected host or MIDI Remote API')
}
function bankChanged() {
    // Never carry an old instrument's values or display text onto another selection.
    for (var i=0; i<rows.length; ++i) {
        rows[i].value=null; rows[i].display=''
    }
}
function unavailable(row) {
    // A numeric-looking name (e.g. #003) can be real. A missing display proves
    // nothing about the preset. Keep the slot visible but do not probe it by writing.
    return /^\s*(?:n\s*\/\s*a(?:\s.*)?)?\s*$/i.test(row.display)
}
function bankInfo() {
    return {profile:'cubase_mapped', app:appName, version:appVersion, session:session,
        active:active, selected:state.track, direct:false, object_write:false,
        automation_write:writeState, parameter_identity_verified:false}
}
function identity() {
    if (!state.mapping) return ''
    if (mappedOnly) return [session,'bank',state.epoch].join('/')
    if (!runtimeIds) return ''
    return [session, state.epoch, channel.getRuntimeID(state.mapping), slot.getRuntimeID(state.mapping)].join('/')
}
page.mOnActivate = function(d, m) {state.mapping = m; state.epoch++; generation++; active=true
    if (direct) { try {direct.activate(m)} catch(e) {directError=String(e)} }
}
page.mOnDeactivate = function(d,m) {
    if (direct && !directError) {try {direct.deactivate(m)} catch(e) {directError=String(e)}}
    if (mappedOnly) {
        writeState=null; bankChanged(); state.track=''; state.plugin=''; state.vendor=''
        if (pending) {var lost=pending; pending=null; send(d,lost.id,{error:'Mapping deactivated before readback'})}
    }
    if (mixdown) { mixdown.armed=null; mixdown.ticket=null; mixdown.clock={}; mixdown.seq++ }
    state.mapping=null; state.epoch++; generation++; active=false; inflight=null; pending=null; effectPending=null
}
channel.mOnTitleChange = function(d, m, title) {
    if (mappedOnly && state.track) {
        bankChanged(); writeState=null
    }
    state.track = title || ''; state.epoch++
}
slot.mOnChangePluginIdentity = function(d, m, name, vendor) {
    if (mappedOnly && state.plugin && (state.plugin !== name || state.vendor !== vendor)) bankChanged()
    state.plugin = name || ''; state.vendor = vendor || ''; state.epoch++
}
function setup(index) {
    var h = zone.makeParameterValue()
    var control = driver.mSurface.makeCustomValueVariable('Parameter ' + (index + 1))
    controls.push(control)
    rows.push({index: index, name: '', group: '', value: null, display: ''})
    page.makeValueBinding(control, h)
    h.mOnTitleChange = function(d, m, group, name) {
        if (mappedOnly && rows[index].name && (rows[index].name !== name || rows[index].group !== (group || ''))) {
            rows[index].value=null; rows[index].display=''
        }
        rows[index].group = group || ''; rows[index].name = name || ''
        state.epoch++
    }
    h.mOnProcessValueChange = function(d, m, value) {
        rows[index].value = value
        if (mappedOnly && pending && pending.index===index) resolvePending(d)
    }
    h.mOnDisplayValueChange = function(d, m, display, unit) {
        rows[index].display = (display || '') + (unit ? ' ' + unit : '')
        if (mappedOnly && pending && pending.index===index) resolvePending(d)
    }
}
for (var i = 0; i < 256; ++i) setup(i)
if (mappedOnly && channel.mValue && channel.mValue.mAutomationWrite) {
    var writeSource = channel.mValue.mAutomationWrite
    page.makeValueBinding(driver.mSurface.makeCustomValueVariable('Selected Automation Write'), writeSource)
    writeSource.mOnProcessValueChange = function(d, m, v) {writeState=v}
}
function send(d, id, result) {
    if (mappedOnly && typeof result.verified==='boolean') {
        result.verification_scope='mapped_value_only'; result.parameter_identity_verified=false
        result.disk_verified=false; result.requery_required=true
    }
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
        if (mappedOnly) {
            mappedHost()
            if (pending) resolvePending(d)
            if (q.action==='hello') {send(d,q.id,bankInfo());return}
            if (q.action==='probe') return // one timeout check, never replay a write
            if (q.action!=='get' && q.action!=='set') throw Error('Use instrument.live.parameters for the selected instrument')
            if (q.action==='set' && writeState!==0) throw Error('Automation Write enabled or unknown; query again with Write off')
        } else {
            if (!runtimeIds) throw Error('Required host IDs unavailable; no control sent')
            if (q.action==='set') {checkHost(); guardAutomation()}
        }
        var token = identity()
        if (q.action === 'get') {
            var start = q.offset || 0, result = []
            if (Math.floor(start) !== start || start < 0 || start >= rows.length) throw Error('Invalid offset')
            for (var k = start; k < Math.min(start + 8, rows.length); ++k) {
                if (rows[k].name && rows[k].value !== null) {
                    if (mappedOnly) rows[k].display_unconfirmed=unavailable(rows[k])
                    result.push(rows[k])
                }
            }
            var reply = {target: token, track: state.track, plugin: state.plugin, vendor: state.vendor,
                parameters: result, next_offset: start + 8 < rows.length ? start + 8 : null, capacity: rows.length}
            if (mappedOnly) {
                reply.profile='cubase_mapped'; reply.automation_write=writeState
                reply.parameter_identity_verified=false
            }
            send(d, q.id, reply)
        } else if (q.action === 'set') {
            if (typeof q.index!=='number' || Math.floor(q.index)!==q.index || q.index<0 || q.index>=rows.length)
                throw Error('Invalid remote bank index')
            var row = rows[q.index]
            if (!token || q.target !== token || !state.plugin || !state.track || !row || !row.name ||
                q.name !== row.name || typeof row.value !== 'number' || !isFinite(row.value) ||
                typeof q.before !== 'number' || !isFinite(q.before) || q.before<0 || q.before>1 ||
                Math.abs(q.before - row.value) > 0.00001) throw Error('Selection or parameter changed; query again')
            if (typeof q.value !== 'number' || !isFinite(q.value) || q.value < 0 || q.value > 1) throw Error('Invalid value')
            if (mappedOnly && unavailable(row)) throw Error('Mapped slot unconfirmed (empty or n/a); verify the actual instrument, no write sent')
            if (pending || inflight || effectPending) throw Error('Previous change is pending')
            if (Math.abs(row.value-q.value) < 0.00001) {send(d,q.id,{verified:true,value:row.value}); return}
            pending = {id:q.id, target:token, index:q.index, requested:q.value, before:row.value, time:new Date().getTime()}
            try {controls[q.index].setProcessValue(d,q.value)} catch(ex) {pending=null; throw ex}
        } else mixerRequest(d,q)
    } catch(e) {if (q && q.id) send(d, q.id, {error:String(e)})}
}
if (runtimeIds) page.mOnIdle = function(d,m) {
    effectIdle(d)
    mixerIdle(d)
    resolvePending(d)
}
function resolvePending(d) {
    if (!pending) return
    var p = pending, value = rows[p.index].value
    if (p.target !== identity()) {pending=null; send(d,p.id,{error:'Target changed before readback'}); return}
    if (mappedOnly && (writeState!==0 || unavailable(rows[p.index]) || new Date().getTime()-p.time>1500)) {
        pending=null; send(d,p.id,{verified:false,value:value,requested:p.requested}); return
    }
    if (typeof value!=='number' || !isFinite(value)) return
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
if (runtimeIds) {
    var remoteBank = page.mHostAccess.mMixConsole.makeMixerBankZone('QQ Daddy MCP')
    remoteBank.includeAudioChannels().includeInstrumentChannels().includeGroupChannels()
        .includeFXChannels().includeSamplerChannels().setFollowVisibility(false)
}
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
if (runtimeIds) {
    for (var ix=0;ix<64;ix++) addStrip(ix)
    var transport = page.mHostAccess.mTransport.mValue
    var transportStrip = {index:-1,title:'Transport',ch:page.mHostAccess.mTransport,values:{
        play:bindValue('play',transport.mStart),stop:bindValue('stop',transport.mStop),
        cycle:bindValue('cycle',transport.mCycleActive)}}
}
var direct = null, directError = ''
try {
    if (runtimeIds && page.mHostAccess.makeDirectAccess) direct=page.mHostAccess.makeDirectAccess(channel)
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
    return {bridge:2,mixdown_dialog_v1:!!mixdown,mixdown_single_v1:!!(mixdown && mixdown.perform),object_write:true,display_write:true,selected_id:active && state.mapping ? channel.getRuntimeID(state.mapping) : null,app:appName,version:appVersion,active:active,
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
    if (q.action==='mixdownProbe' || q.action==='mixdownDialog' || q.action==='mixdownSingle') {mixdownRequest(d,q); return}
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
if (runtimeIds && channel.mInsertAndStripEffects && channel.mInsertAndStripEffects.makeInsertEffectViewer) {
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


// Only the two fixed Cubase commands. A normal dialog request can never submit.
// The client must independently verify the single-output dialog and current file
// identity. Output strips never shift the existing 64 mixer indices.
function observeOutput(bank,holder) {
    var ch=bank.makeMixerBankChannel(), row={title:'',channel:ch}
    ch.mOnTitleChange=function(d,m,name) {
        if (row.title!==(name || '')) {row.title=name || '';holder.seq++}
    }
    holder.outputs.push(row)
}
function outputList() {
    var r=[]
    for (var i=0;mixdown.outputs && i<mixdown.outputs.length;++i) {
        var row=mixdown.outputs[i]
        if (row.title) r.push({name:row.title,slot:i})
    }
    return r
}
var mixdown = null
function setupMixdown() {
    if (!runtimeIds || config.host!=='Cubase' || appName!=='Cubase' || !/^14\./.test(appVersion) ||
        typeof page.makeCommandBinding!=='function') return
    var display=page.mHostAccess.mTransport.mTimeDisplay
    if (!display || !display.mPrimary || !display.mSecondary || !transport.mRecord) return
    var holder={ticket:null, clock:{}, seq:0}
    function clock(obj,k) {
        obj.mOnChange=function(d,m,t,f) {
            holder.clock[k]=[String(t),String(f)]
            holder.seq++
        }
    }
    clock(display.mPrimary.mCycleLocatorLeft,'left')
    clock(display.mPrimary.mCycleLocatorRight,'right')
    clock(display.mSecondary.mCycleLocatorLeft,'left2')
    clock(display.mSecondary.mCycleLocatorRight,'right2')
    holder.record=bindValue('mixdown record status',transport.mRecord)
    holder.open=driver.mSurface.makeCustomValueVariable('QQ Daddy Single Mixdown Dialog')
    var binding=page.makeCommandBinding(holder.open,'File','Export Audio Mixdown')
    if (binding && typeof binding.filterByValue==='function') binding.filterByValue(1)
    mixdown=holder
    try {
        var bank=page.mHostAccess.mMixConsole.makeMixerBankZone('QQ Daddy Output Check')
        if (!bank.includeOutputChannels) return
        holder.outputs=[]
        bank.includeOutputChannels().setFollowVisibility(false)
        for (var i=0;i<8;++i) observeOutput(bank,holder)
        var cmd=driver.mSurface.makeCustomValueVariable('QQ Daddy Checked Single Export')
        var b=page.makeCommandBinding(cmd,'Audio Export','Perform Audio Export')
        if (b && typeof b.filterByValue==='function') b.filterByValue(1)
        if (b) {holder.perform=cmd;holder.binding=b}
    } catch (err) {holder.perform=null}
}
try {setupMixdown()} catch(mixInitError) {mixdown=null}
function mixdownRequest(d,q) {
    if (!mixdown || config.host!=='Cubase' || q.session!==session ||
        q.generation!==generation || !/^[0-9a-f]{24}$/.test(q.id)) throw Error('No matching Cubase 14 mixdown bridge')
    var v=transportStrip.values, now=new Date().getTime()
    if (inflight || pending || effectPending || v.play.value!==0 || v.stop.value!==1 ||
        mixdown.record.value!==0) throw Error('Require verified stopped transport and no pending edits')
    var guard=[generation,state.epoch,mixdown.seq,v.play.rev,v.stop.rev,mixdown.record.rev].join('/')
    if (q.action==='mixdownProbe') {
        mixdown.ticket={nonce:q.id,guard:guard,at:now}
        send(d,q.id,{session:session,generation:generation,guard:guard,nonce:q.id,
            clock:mixdown.clock,stopped:true,outputs:outputList(),single:!!mixdown.perform})
        return
    }
    var ticket=mixdown.ticket
    mixdown.ticket=null
    if (!ticket || q.nonce!==ticket.nonce || q.guard!==guard ||
        guard!==ticket.guard || now-ticket.at<0 || now-ticket.at>4000)
        throw Error('Expired mixdown check or changed project, transport or locators')
    var prev=mixdown.armed
    mixdown.armed=null
    if (q.action==='mixdownSingle') {
        if (!prev || !mixdown.perform || prev.guard!==guard || q.dialog!==prev.dialog ||
            q.plan!==prev.plan || q.bus!==prev.bus || now<prev.at || now-prev.at>120000 ||
            typeof q.review!=='string' || !/^[a-f0-9]{64}$/.test(q.review))
            throw Error('No matching single export dialog')
        if (mixdown.binding.canPerform && !mixdown.binding.canPerform(state.mapping))
            throw Error('Export is not available in the current context')
        // Consume the dialog before triggering. A timeout never arms another export.
        mixdown.perform.setProcessValue(d,1)
        mixdown.perform.setProcessValue(d,0)
        send(d,q.id,{session:session,requested:'single_export',dialog:prev.dialog,export_confirmed:false})
        return
    }
    if (q.action!=='mixdownDialog') throw Error('Unknown mixdown operation')
    if (q.single===true) {
        var outs=outputList(), found=0
        for (var n=0;n<outs.length;n++) if (outs[n].name===q.bus) found++
        if (!mixdown.perform || found!==1 || !q.bus || typeof q.plan!=='string' ||
            !/^[a-f0-9]{64}$/.test(q.plan)) throw Error('Single export output not identified')
        mixdown.armed={at:now,dialog:q.id,plan:q.plan,bus:q.bus,guard:guard}
    }
    mixdown.open.setProcessValue(d,1)
    mixdown.open.setProcessValue(d,0)
    send(d,q.id,{session:session,requested:'export_dialog',single_dialog:q.single===true?q.id:null,
        export_confirmed:false})
}
