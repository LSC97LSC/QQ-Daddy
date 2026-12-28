"""Portable local HTML review with the source recording and both note layers."""
import html
import json


def write_review(path,wav,original,edited,grid,report):
    def pack(notes):
        return [[round(n['start_s'],5),round(n['end_s'],5),n['pitch_midi']] for n in notes]
    layers=json.dumps([pack(original),pack(edited)],separators=(',',':'))
    beats=[round(grid.time(i),5) for i in range(max(0,int(grid.beat(report['duration_seconds'])))+1)]
    page="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>QQ Daddy · 扒谱核对</title><style>
body{max-width:1080px;margin:auto;padding:3rem 1.1rem;background:#162127;color:#ecf3f2;font:16px/1.5 system-ui,sans-serif}h1{font-size:clamp(1.5rem,4vw,2.7rem);margin:0 0 .7rem}p{color:#b4c6ca}audio,canvas{width:100%}canvas{display:block;background:#101b22;height:310px;cursor:crosshair}fieldset{border:0;padding:0;display:flex;gap:1rem;margin:1rem 0}label{white-space:nowrap}button{font:inherit;color:#183238;background:#a1dbcf;border:0;border-radius:.3rem;padding:.35rem .8rem;cursor:pointer}small{color:#aebbc0}output{font-variant-numeric:tabular-nums}</style>
<h1>@@NAME@@</h1><p>原稿 @@BEFORE@@ 音 · 修改稿 @@AFTER@@ 音 · @@COUNT@@ 个起音已对齐</p>
<p>@@GRID@@</p><audio controls preload="metadata" src="@@AUDIO@@"></audio>
<fieldset><label><input type="checkbox" id="before" checked> 原稿</label><label><input type="checkbox" id="after" checked> 修改稿</label><button id="back">前 8 秒</button><button id="next">后 8 秒</button><output id="stamp"></output></fieldset>
<canvas aria-label="原稿和修改稿钢琴卷帘。点击定位原音。"></canvas>
<p><small>灰色为原稿，青色为修改稿。竖线表示四分音符拍点。点击音符所在位置可定位原音。Edited.mid 含修改后的音符和速度图。</small></p>
<script>const notes=@@NOTES@@,beats=@@BEATS@@,duration=@@DURATION@@;
const audio=document.querySelector('audio'),canvas=document.querySelector('canvas'),ctx=canvas.getContext('2d');let start=0;
const span=Math.min(16,duration);const allKeys=notes.flat().map(e=>e[2]);let lo=127,hi=0;for(const key of allKeys){lo=Math.min(lo,key);hi=Math.max(hi,key)}lo=Math.max(0,lo-2);hi=Math.min(127,hi+2);
function draw(){const t=audio.currentTime||0;if(!audio.paused&&(t<start||t>=start+span))start=Math.min(Math.max(0,duration-span),Math.floor(t/span)*span);
const w=canvas.clientWidth,h=canvas.clientHeight,dpr=devicePixelRatio||1;if(canvas.width!==Math.round(w*dpr)||canvas.height!==Math.round(h*dpr)){canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr)}ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,w,h);const x=s=>(s-start)*w/span,row=h/(hi-lo+1);
for(const s of beats){if(s>=start&&s<start+span){ctx.fillStyle='#32444a';ctx.fillRect(x(s),0,1,h)}}
for(const [i,layer] of notes.entries()){if(!document.querySelector(i?'#after':'#before').checked)continue;ctx.fillStyle=i?'#78dbc4':'#8e9ca7';for(const [a,b,k] of layer){if(a<start+span&&b>start)ctx.fillRect(x(a),(hi-k)*row+(i ? 0.5 : 0)*row,Math.max(1,x(b)-x(a)),Math.max(1,row*.43))}}
ctx.fillStyle='#ffd68a';ctx.fillRect(x(t),0,2,h);document.querySelector('#stamp').textContent=t.toFixed(3)+' s';}
canvas.onclick=e=>{audio.currentTime=Math.min(duration,start+e.offsetX/canvas.clientWidth*span);draw()};
for(const [id,dir] of [['back',-1],['next',1]])document.querySelector('#'+id).onclick=()=>{audio.pause();start=Math.max(0,Math.min(Math.max(0,duration-span),start+8*dir));audio.currentTime=start;draw()};
document.querySelectorAll('input').forEach(el=>el.onchange=draw);audio.ontimeupdate=draw;audio.onloadedmetadata=draw;window.onresize=draw;draw();</script></html>"""
    import re
    vals={'NAME':html.escape(wav.stem),'AUDIO':html.escape(wav.as_uri(),quote=True),'BEFORE':len(original),
          'AFTER':len(edited),'GRID':('拍点需复核，可用同起点的鼓轨或全曲重新定拍。' if report['estimated_grid'].get('review_recommended') else '速度图已保存到 MIDI。'),'COUNT':report['aligned_onsets'],'NOTES':layers,'BEATS':json.dumps(beats),
          'DURATION':json.dumps(report['duration_seconds'])}
    path.write_text(re.sub(r'@@([A-Z]+)@@',lambda m:str(vals[m[1]]),page),encoding='utf8')
