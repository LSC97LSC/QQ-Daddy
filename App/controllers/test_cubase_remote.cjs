// Real QQ Daddy script and SysEx. Simulated Steinberg API only. No MIDI/DAW I/O.
const fs = require('fs'), vm = require('vm'), assert = require('assert')
const path = require('path')
const readline = require('readline').createInterface({input: process.stdin})
let state
function factory(opts) {
    const legacy=!opts.modern, d={}, m={}, input={}, params=[], strips=[], auto={}
    const calls={packets:[],writes:[],count:0,late:[],mode:'normal'}
    const out={sendMidi(device,p) {
        assert.strictEqual(device,d)
        assert(p.length<1024 && p[0]===240 && p[p.length-1]===247)
        calls.packets.push(p)
    }}
    const slot={mParameterBankZone:{makeParameterValue(){let o={};params.push(o);return o}}}
    const ch={mInstrumentPluginSlot:slot,mValue:opts.noAuto?{}:{mAutomationWrite:auto}}
    const access={mTrackSelection:{mMixerChannel:ch}}
    const page={mHostAccess:access,makeValueBinding(knob,h) {
        knob.setProcessValue=(device,v)=>{
            calls.writes.push(v)
            if (calls.mode==='silent') return
            if (calls.mode==='switch') ch.mOnTitleChange(d,m,'Next')
            h.mOnDisplayValueChange(d,m,'-7.3','dB')
            if (calls.mode==='display') return
            const feed=()=>h.mOnProcessValueChange(d,m,Math.fround(calls.mode==='snap'?0.45:v))
            if (calls.mode==='queued') calls.late.push(feed)
            else feed()
        }
    }}
    if (!legacy) {
        ch.getRuntimeID=()=>10; slot.getRuntimeID=()=>99
        const bank={makeMixerBankChannel(){
            const index=strips.length, s={getRuntimeID:()=>10+index,mValue:{mAutomationWrite:{},mVolume:{}}}
            strips.push(s); return s
        }}
        for(const name of ['includeAudioChannels','includeInstrumentChannels','includeGroupChannels',
                           'includeFXChannels','includeSamplerChannels','setFollowVisibility']) bank[name]=()=>bank
        access.mMixConsole={makeMixerBankZone:()=>bank}
        access.mTransport={mValue:{mStart:{},mStop:{},mCycleActive:{}}}
        access.makeDirectAccess=()=>({activate(){},deactivate(){}})
    } else {
        // v1.0 cannot run this callback, even on a mapped value change.
        Object.defineProperty(page,'mOnIdle',{set(){throw Error('Requires v1.1')}})
        Object.defineProperty(ch,'mInsertAndStripEffects',{get(){throw Error('Unexpected mixer access')}})
    }
    const driver={mMapping:{makePage:()=>page},mSurface:{makeCustomValueVariable:()=>({})},
        mPorts:{makeMidiInput:()=>input,makeMidiOutput:()=>out}, makeDetectionUnit(){return {
            detectPortPair(){return this},expectInputNameEquals(v){assert.strictEqual(v,opts.config.input);return this},
            expectOutputNameEquals(v){assert.strictEqual(v,opts.config.output);return this}}}}
    const dialogCalls=[],outputs=[]
    function setLocators(l=0,r=48000,f='Samples') {
        if(!opts.mixdown) return
        const times=access.mTransport.mTimeDisplay.mSecondary
        times.mCycleLocatorLeft.mOnChange(d,m,String(l),f)
        times.mCycleLocatorRight.mOnChange(d,m,String(r),f)
    }
    if(opts.mixdown) {
        const ruler=()=>({mCycleLocatorLeft:{},mCycleLocatorRight:{}})
        access.mTransport.mTimeDisplay={mPrimary:ruler(),mSecondary:ruler()}
        access.mTransport.mValue.mRecord={}
        const oldZone=access.mMixConsole.makeMixerBankZone
        const outBank={includeOutputChannels(){return this},setFollowVisibility(){return this},
            makeMixerBankChannel(){const c={};outputs.push(c);return c}}
        access.mMixConsole.makeMixerBankZone=(name)=>name==='QQ Daddy Output Check'?outBank:oldZone(name)
        page.makeCommandBinding=(control,category,command)=>{
            assert.deepStrictEqual([category,command],category==='File' ?
                ['File','Export Audio Mixdown']:['Audio Export','Perform Audio Export'])
            control.setProcessValue=(dev,v)=>{if(v===1)dialogCalls.push(command)}
            return {filterByValue:v=>assert.strictEqual(v,1)}
        }
    }
    const api={makeDeviceDriver:()=>driver}
    if (opts.app || opts.version) api.mDefaults={getAppName:()=>opts.app||'',
        mAppVersion:opts.version?{getVersionString:()=>opts.version}:undefined}
    const ctx={require(name){assert.strictEqual(name,'midiremote_api_v1');return api}}
    const source=fs.readFileSync(opts.script||path.join(__dirname,'../instrument_host/QQ_Daddy_Remote.js'),'utf8')
    vm.runInNewContext(source.replace('__QQ_DADDY_CONFIG__',()=>JSON.stringify(opts.config)),ctx)
    assert.strictEqual(params.length,256)
    assert.strictEqual(strips.length,legacy?0:64)
    function select(o) {
        ch.mOnTitleChange(d,m,o.title||'Test 1')
        slot.mOnChangePluginIdentity(d,m,'Kontakt 8','Example','8','VST3')
        if(!legacy) {
            strips[0].mOnTitleChange(d,m,'Test 1')
            strips[0].mValue.mAutomationWrite.mOnProcessValueChange(d,m,0)
            strips[0].mValue.mVolume.mOnProcessValueChange(d,m,.55)
        }
        if(auto.mOnProcessValueChange && !o.unknown) auto.mOnProcessValueChange(d,m,0)
        params.forEach((h,i)=>{
            h.mOnTitleChange(d,m,'参数组',i===1?'Modern Valve':'#'+String(i).padStart(3,'0'))
            if (!o.stale) {
                h.mOnProcessValueChange(d,m,i===1&&!o.empty?0.27035000920295715:0)
                h.mOnDisplayValueChange(d,m,i<21&&!o.empty?'-10.0':'n/a','')
            }
        })
    }
    page.mOnActivate(d,m);select(opts)
    if(opts.mixdown) {
        if(outputs.length)outputs[0].mOnTitleChange(d,m,'Stereo Out')
        setLocators()
        let t=access.mTransport.mValue
        t.mStart.mOnProcessValueChange(d,m,0)
        t.mStop.mOnProcessValueChange(d,m,1)
        t.mRecord.mOnProcessValueChange(d,m,0)
    }
    return o=>{
        calls.packets=[]
        if(o.mode) calls.mode=o.mode
        if(o.w!==undefined) (legacy?auto:strips[0].mValue.mAutomationWrite).mOnProcessValueChange(d,m,o.w)
        if(o.select) select(o)
        if(o.plugin) slot.mOnChangePluginIdentity(d,m,o.plugin,'Example')
        if(o.rename) params[1].mOnTitleChange(d,m,'参数组',o.rename)
        if(o.off) page.mOnDeactivate(d,m)
        if(o.on) {page.mOnActivate(d,m);select(o)}
        if(o.bus)outputs[o.bus[0]].mOnTitleChange(d,m,o.bus[1])
        if(o.locators)setLocators(...o.locators)
        if(o.playing!==undefined)access.mTransport.mValue.mStart.mOnProcessValueChange(d,m,o.playing)
        if(o.bytes) input.mOnSysex(d,o.bytes)
        if(o.flush) calls.late.splice(0).forEach(f=>f())
        if(!legacy && !o.skipIdle) page.mOnIdle(d,m)
        return {dialogCalls:dialogCalls,packets:calls.packets,writes:calls.writes.length}
    }
}
readline.on('line',line=>{
    const msg=JSON.parse(line)
    if(msg.init) state=factory(msg.init)
    process.stdout.write(JSON.stringify(state(msg))+'\n')
})

