"""No project or user DAW required. Run in a fresh QA home."""
from pathlib import Path
import os,sys,subprocess,stat,shlex,shutil,hashlib,json,traceback
import xml.etree.ElementTree as ET
app=Path.cwd()/'App'
sys.path[:0]=[str(app),str(app/'prism')]
edition=os.environ['QD_EDITION']
w=Path(os.environ['QD_WORK']).resolve()
root=w/'fixtures'
assert Path.home().resolve()==w/'home' and edition in ('lite','full') and sys.platform=='darwin'
from unittest.mock import patch
import product_edition,mcp_history as hist
res=w/('test-'+edition)
res.mkdir()
from parity_cli import make
cli=make(w,app,edition)
installed=next(p for p in Path(sys.executable).parents if p.name=='QQ Daddy.app')
os.environ['QQ_DADDY_QA_APP']=str(installed)
cache=Path.home()/'Library/Preferences/QA/VST3 Cache/vst3plugins.xml'
cache.parent.mkdir(exist_ok=True,parents=True)
rows=ET.Element('plugins')
cid='ABCDEF019182FAEB51696E6751736370'
for name,ident in [('QQ Super Compression',cid),('DB-5035 Qing Compressor','ABCDEF019182FAEB4364784144623351')]:
    p=root/('Library/Audio/Plug-Ins/VST3/'+name+'.vst3')
    assert p.is_dir(),name
    plug=ET.SubElement(rows,'plugin')
    ET.SubElement(plug,'path').text=str(p)
    c=ET.SubElement(plug,'class')
    for k,v in dict(name=name,cid=ident,category='Audio Module Class',subCategories='Fx').items():ET.SubElement(c,k).text=v
from instrument_catalog import inventory
matches={i['cid'] for i in inventory(include_effects=True) if Path(i['plugin_path']).is_relative_to(root.resolve())}
assert len(matches)==4 and cid in matches, matches
assert not any(i['cid'] in matches for i in inventory())
print('PASS VST3 metadata discovery, four effects, no DAW cache',flush=True)
# Deliberately leave the Steinberg cache absent on the controlled test host.
# If another installation has the same CID, pin the fixture for the audio test.
if sum(1 for i in inventory(include_effects=True) if i['cid']==cid)>1:
    ET.ElementTree(rows).write(cache,encoding='utf-8')
failed=False
with patch.object(hist,'_path',lambda p:hist._mac_path(p,root/'Library',root/'Applications')):
    for provider in hist.PROVIDERS:
        r=hist._list(provider)
        print('HISTORY',edition,provider,r['status'],flush=True)
        if r['status'] not in (('no_instances','available') if provider in hist.DIRECT else ('host_readonly_helper_missing',)):failed=True
for cmd in [[sys.executable,'-B','App/controllers/test_display_render.py',str(cli),'--cid',cid]]:
    result=subprocess.run(cmd,timeout=130)
    if result.returncode:failed=True
def verify_more():
    import unittest,zipfile,runpy
    sys.path.insert(0,str(app/'controllers'))
    # Keep the same synthetic cases on both platforms. Non-shipping test audio
    # is encoded once with the Windows test encoder and decoded natively here.
    import test_dual_platform,test_display_frames,test_plugin_history,test_cubase_mixdown,test_plugin_display
    tests=unittest.TestSuite()
    for mod in [test_dual_platform,test_display_frames,test_plugin_history,test_cubase_mixdown,test_plugin_display]:
        for cls in unittest.defaultTestLoader.loadTestsFromModule(mod):
            for item in cls:
                if item._testMethodName!='test_mp3':tests.addTest(item)
    assert unittest.TextTestRunner(verbosity=1).run(tests).wasSuccessful()
    import mixdown_audio
    sample=Path('packaging/macos/qa-tone.mp3')
    data=mixdown_audio.verify(dict(output=str(sample.resolve()),encoding='MP3_320',sample_rate=48000,left_seconds=0,right_seconds=1))
    assert data['bitrate_kbps']==320 and not data['silent']
    print('PASS MP3 48 kHz 320 kbps',data['frames'],flush=True)
    with zipfile.ZipFile(next(Path('packaging/agent-kits',edition).glob('*.zip'))) as archive:
        idx=json.loads(archive.read('Agent接口索引.json'))
        assert idx['version']==product_edition.current.version and idx['cli']['edition_has_stems']==(edition=='full')
        cmds=[dict(jsonrpc='2.0',id=1,method='initialize'),dict(jsonrpc='2.0',id=2,method='tools/list')]
        rv=subprocess.check_output([cli,'--daw-mcp'],input=''.join(json.dumps(q)+'\n' for q in cmds).encode(),timeout=20)
        reply=[json.loads(line)['result'] for line in rv.splitlines()]
        assert reply[1]['tools']==idx['mcp']['tools'] and reply[0]['serverInfo']['version']==idx['version']
        native=next(t for t in reply[1]['tools'] if t['name']=='cubase_mixdown_native')
        assert native['inputSchema']['properties']['action']['enum']==idx['cubase_mixdown']['isolated']['actions']
        import mixdown_adapter as adapter
        isolated=idx['cubase_mixdown']['isolated']
        assert archive.read(isolated['optional_dedicated_driver'])==adapter.template().encode('utf8')
        for action in ('open_dialog','prepare_single','review_single','submit_single','collect'):
            assert action in isolated['actions']
            assert action.encode() in archive.read('00-先读我.md')
        import mixdown_window, mixdown_single
        assert mixdown_window.sys.platform=='darwin'
        assert 'no_queue_jobs' in mixdown_single.CHECKS
        # Do not require a running host or simulator to verify sample precision.
        import mixdown_native as native_check
        clock={'left':['0:00:00:06','时码'],'right':['0:00:05:18','时码']}
        plan=dict(left_seconds=.25,right_seconds=5.75)
        try:native_check._match_range(clock,plan,48000)
        except ValueError:pass
        else:raise AssertionError('Timecode was accepted as samples')
        clock.update(left2=['12000','Samples'],right2=['276000','Samples'])
        assert native_check._match_range(clock,plan,48000)==[12000,276000]
        print('PASS isolated mixdown schema and clock guard. No DAW execution.',flush=True)
        print('PASS zip and CLI contract',len(idx['mcp']['tools']),flush=True)
        for name in ('Melody.cpr','cubase_mixdown.py','drum_machine14.py','drum_machine14.layout.gz','display_preview.py'):
            (res/name).write_bytes(archive.read(name))
    subprocess.run([sys.executable,'-B',str(res/'cubase_mixdown.py'),'--cli',str(cli),'demo'],timeout=60,check=True)
    drum=res/'Drum Test'
    for args in (['demo','--out',drum],['verify',drum]):
        subprocess.run([sys.executable,'-B',res/'drum_machine14.py',*args],check=True,timeout=60)
    drum_cpr=next(drum.glob('*.cpr')).read_bytes()
    assert (str(drum/'Audio')+'/').encode() in drum_cpr and (str(drum/'Audio')+'\\').encode() not in drum_cpr
    print('PASS Drum Machine file readback, local Audio path',flush=True)
    for flag in ('--daw-mcp','--cubase-mcp','--nuendo-mcp'):
        req=b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n'
        tools=json.loads(subprocess.check_output([cli,flag],input=req,timeout=35))['result']['tools']
        assert len(tools)==len({t['name'] for t in tools}) and any(t['name']=='plugin_display' for t in tools)
        if flag=='--daw-mcp':
            assert idx['mcp']['tools']==tools
        print('PASS catalog',edition,flag,len(tools),flush=True)
    demo=res/'Plugin Display'
    command=[sys.executable,'-B',res/'display_preview.py',cli,drum/'Audio/QQ Drum Print.wav',cid,demo,'--seconds','1.5']
    subprocess.run(command,check=True,timeout=90)
    data=json.loads((demo/'preview.json').read_bytes())
    import wave
    with wave.open(str(demo/'audio.wav'),'rb') as audio:
        assert audio.getnframes()==72000 and audio.getframerate()==48000
    assert data['server']['version']==idx['version'] and data['display']['same_instance_audio']
    assert len(list(demo.glob('*.png')))==4
    print('PASS plugin_display effect: four PNG, 72000 frames, same instance',flush=True)
    subprocess.run([sys.executable,'-B','App/controllers/check_display_idle.py',
                    installed/'Contents/MacOS/QQ Daddy CLI',cli],check=True,timeout=120)
    with patch.object(hist,'_path',lambda p:hist._mac_path(p,root/'Library',root/'Applications')):
        from check_history_db import run
        run(w,root)
        from check_history_wire import run as check_helpers
        check_helpers(w)
try:verify_more()
except Exception:
    traceback.print_exc()
    failed=True
if failed:raise SystemExit(1)
print('PASS',edition,product_edition.FULL.version,'native preview and helper checks')

