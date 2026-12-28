// Standalone controller protocol test. Never accesses physical/virtual MIDI.
const fs=require("fs"), vm=require("vm"), assert=require("assert")
let vol=0.4, output, receiver
const value = (v)=>({get:()=>v, markInterested(){}, addValueObserver(){}})
const volume={...value(0),get:()=>vol,set(v){vol=v},displayedValue:()=>value("test dB")}
const host={
 defineController(){},defineMidiPorts(){},
 getMidiInPort:()=>({setSysexCallback(fn){receiver=fn}}),
 getMidiOutPort:()=>({sendSysex(hex){output=Buffer.from(hex,"hex")}}),
 createTrackBank:()=>({getItemAt:(i)=>({exists:()=>value(i<2),name:()=>value("鼓"+i),volume:()=>volume})}),
 createTransport:()=>({isArrangerRecordEnabled:()=>value(false)}),
 getProject:()=>({name:()=>value("QA")})}
const ctx={host,loadAPI(){}}
vm.runInNewContext(fs.readFileSync(__dirname+"/QQ_Daddy_Bitwig.control.js","utf8"),ctx)
ctx.init()
function send(q){
 output=null
 const req={...q,host:"Bitwig Studio",id:"9".repeat(24)}
 const data=Buffer.concat([Buffer.from([240,125,81,68,1,1]),Buffer.from(JSON.stringify(req).replace(/[^\x00-\x7f]/g,c=>"\\u"+c.charCodeAt(0).toString(16).padStart(4,'0'))),Buffer.from([247])])
 receiver(data.toString('hex'))
 return JSON.parse(output.subarray(6,-1)).result
}
const {session}=send({action:"hello"})
const [ch]=send({action:"list",offset:0,session}).channels
assert.strictEqual(ch.name,"鼓0")
const s=send({session,action:'strip',index:0})
const write={session,action:"fader",parameter:"volume",index:0,name:ch.name,target:s.target,revision:s.revision,before:s.volume,value:.6}
assert(send({...write,name:"wrong"}).error)
assert(send(write).requested)
assert.strictEqual(send({session,action:"strip",index:0}).volume,.6)
assert(send(write).error)
ctx.reset()
assert(send({...write,before:.6}).error)
console.log('Bitwig protocol simulated, write, stale value, stale session passed')
