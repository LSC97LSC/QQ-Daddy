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
page.mOnActivate = function(d, m) {state.mapping = m; state.epoch++}
page.mOnDeactivate = function() {state.mapping = null; state.epoch++}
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
            if (pending) throw Error('Previous change is pending')
            if (Math.abs(row.value-q.value) < 0.00001) {send(d,q.id,{verified:true,value:row.value}); return}
            pending = {id:q.id, target:token, index:q.index, requested:q.value, before:row.value, time:new Date().getTime()}
            controls[q.index].setProcessValue(d,q.value)
        } else throw Error('Unknown request')
    } catch(e) {if (q && q.id) send(d, q.id, {error:String(e)})}
}
page.mOnIdle = function(d,m) {
    if (!pending) return
    var p = pending, value = rows[p.index].value
    if (p.target !== identity()) {pending=null; send(d,p.id,{error:'Target changed before readback'}); return}
    if (Math.abs(value-p.requested)<0.00001 || Math.abs(value-p.before)>0.00001) {
        pending=null; send(d,p.id,{verified:Math.abs(value-p.requested)<0.00001, value:value, requested:p.requested}); return
    }
    if (new Date().getTime()-p.time>1500) {pending=null; send(d,p.id,{verified:false,value:value,requested:p.requested})}
}

