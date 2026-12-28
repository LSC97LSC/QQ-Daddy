"""Real stdio tool dispatch and adapter JS, simulated Steinberg host. Never open a DAW."""
import json
import sys
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import soundfile as sf

import test_cubase_remote as remote
from test_cubase_mixdown import sample, set_cycle, run, spec
import mcp_mixdown as m
import mixdown_native as n
import cubase_dialog as dialog


class Isolated(unittest.TestCase):
    start=remote.Remote.start
    finish=remote.Remote.finish
    cmd=remote.Remote.cmd
    send=remote.Remote.send

    def setUp(self):
        m.JOBS.clear()
        self.addCleanup(m.JOBS.clear)
        remote.Remote.setUp(self)
        self.start(modern=True,app='Cubase',version='14.0.41',mixdown=True)
        self.pid=13531
        self.proc=SimpleNamespace(pid=self.pid,poll=lambda:None)
        self.found=set()
        self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        def fake_start(exe,c):
            self.found.add(self.pid)
            return self.proc
        def mock(obj,name,**kw):
            return self.stack.enter_context(patch.object(obj,name,**kw))
        self.launch=mock(n.host,'start',side_effect=fake_start)
        self.front=mock(n.host,'front_project',return_value=True)
        mock(n.host,'instances',side_effect=lambda:set(self.found))
        mock(n.host,'executable',return_value='fake')
        self.snap=dict(available=True,pid=self.pid,fingerprint='test')
        self.button=mock(dialog,'inspect_or_invoke',side_effect=self.observe)
        self.closed=mock(n,'_closed',return_value=True)
        self.cpr=self.tmp/'合成.cpr'
        self.cpr.write_bytes(set_cycle(sample(),0,1))
        from native_pool import reference_media
        reference_media(self.cpr,self.cpr,{})
        self.output=self.tmp/'New.wav'
        self.sha=m.digest(self.cpr)
        (self.tmp/'Mixdown').mkdir()
        self.old=self.tmp/'Mixdown'/'Old.wav'
        self.old.write_bytes(b'old file')
        self.args=spec(self.cpr,self.output)
        self.pcm=np.column_stack([np.sin(np.arange(48000)*.01),np.cos(np.arange(48000)*.03)])*.25
        self.request=run('preflight',**self.args)
        self.j=m.JOBS[self.request['job']]
        self.kw=dict(job=self.request['job'],plan_sha256=self.request['plan_sha256'])

    def observe(self,plan,expected=None):
        if expected is None:return self.snap
        self.assertEqual(expected,self.snap)
        self.assertEqual(plan['isolated_pid'],self.pid)
        self.assertNotEqual(plan['source'],str(self.cpr))
        self.assertEqual(Path(plan['output']),self.j['stage'])
        return dict(invocation='requested')

    def op(self,act,**kw):
        return run('native',**self.kw,action=act,**kw)

    def begin(self):
        self.assertEqual(self.request['native_blockers'],[])
        self.assertEqual(self.op('launch',allow_isolated_launch=True)['state'],'launched')
        self.assertEqual(self.sha,m.digest(self.j['clone']))

    def guard(self):
        self.assertEqual(m.digest(self.cpr),self.sha)
        self.assertEqual(self.old.read_bytes(),b'old file')

    def test_queue_opt_in(self):
        import mixdown_view as view
        with self.assertRaises(ValueError):
            self.op('launch',allow_isolated_launch=True,temporary_queue_view=True)
        self.launch.assert_not_called()
        with patch.object(view,'inspect',return_value=dict(expanded=True,state='none')):
            self.assertTrue(self.op('check',temporary_queue_view=True)['queue_view']['expanded'])
        with patch.object(view,'begin',return_value=dict(state='unchanged')) as start:
            r=self.op('launch',allow_isolated_launch=True,temporary_queue_view=True,empty_queue_confirmed=True)
            self.assertEqual(r['queue_view']['state'],'unchanged')
            start.assert_called_once()
        with self.assertRaises(ValueError):self.op('open_dialog')
        self.assertFalse(self.cmd()['dialogCalls'])

    def test_failed_launch_restores_view(self):
        import mixdown_view as view
        self.launch.side_effect=OSError('stopped before launch')
        with patch.object(view,'begin',return_value=dict(token='test')),patch.object(view,'restore') as cleanup:
            with self.assertRaises(OSError):
                self.op('launch',allow_isolated_launch=True,temporary_queue_view=True,empty_queue_confirmed=True)
            cleanup.assert_called_once_with('test')

    def test_pipeline(self):
        self.begin()
        self.assertEqual(self.op('export')['state'],'submitted')
        self.assertEqual(self.cmd()['dialogCalls'],['Export Audio Mixdown'])
        self.assertEqual(self.button.call_count,2)
        for op in ('export','review','launch'):
            with self.assertRaises(ValueError):self.op(op)
        self.assertEqual(self.op('collect')['file_state'],'waiting_for_file')
        self.j['stage'].touch()
        self.assertEqual(self.op('collect')['file_state'],'empty')
        sf.write(self.j['stage'],self.pcm,48000,subtype='PCM_24')
        self.assertEqual(self.op('collect')['file_state'],'writing')
        self.j['since']-=3
        self.closed.return_value=False
        self.assertEqual(self.op('collect')['file_state'],'stable')
        self.assertFalse(self.output.exists())
        self.closed.return_value=True
        ref=self.tmp/'manual.wav'
        sf.write(ref,self.pcm*.8,48000,subtype='PCM_24')
        with self.assertRaisesRegex(ValueError,'differs'): self.op('collect',reference=str(ref))
        self.assertFalse(self.output.exists())
        sf.write(ref,self.pcm,48000,subtype='PCM_24')
        r=self.op('collect',reference=str(ref))
        self.assertTrue(r['file_verified'] and r['comparison']['identical'])
        self.assertFalse(r['headless'] or r['live_limiter_verified'] or r['mix_approved'])
        self.assertEqual(r['frames'],48000)
        self.assertEqual(m.digest(self.output),m.digest(ref))
        self.assertEqual(self.cmd()['dialogCalls'],['Export Audio Mixdown'])
        self.assertEqual(self.op_status()['sha256'],r['sha256'])
        self.guard()

    def op_status(self):
        return run('status',job=self.kw['job'])

    def test_check_without_command(self):
        self.assertTrue(self.op('check')['can_attempt_launch'])
        self.assertFalse(self.op('check')['host_started'])
        self.found.add(40)
        self.assertIn('host_in_use', self.op('check')['blockers'])
        self.launch.assert_not_called()
        self.button.assert_not_called()
        self.assertFalse(self.cmd()['dialogCalls'])
        self.assertEqual(self.j['state'],'awaiting_review')
        with self.assertRaises(ValueError):self.op('check',allow_isolated_launch=True)
        self.guard()

    def test_factory_shadow(self):
        exe=self.tmp/'Cubase14.exe'
        local=self.tmp/'midiremote_factory_scripts/Local/Qing Audio/QQ Daddy Cubase/Qing Audio_QQ Daddy Cubase.js'
        local.parent.mkdir(parents=True)
        local.write_bytes(b'older')
        self.found.clear()
        with patch.object(n.host,'executable',return_value=exe):
            self.assertIn('factory_adapter_conflict',str(self.op('check')['blockers']))
            with self.assertRaisesRegex(ValueError,'factory_adapter_conflict'):
                self.op('launch',allow_isolated_launch=True)
        self.assertEqual(local.read_bytes(),b'older')
        self.launch.assert_not_called()

    def test_relocated(self):
        moved=self.tmp/'Moved'
        moved.mkdir()
        src=moved/self.cpr.name
        src.write_bytes(self.cpr.read_bytes())
        r=run('preflight',**dict(self.args,source=str(src)))
        self.assertEqual(r['saved_bus']['working_folder'],'moved')
        self.assertIn('working_folder_moved',r['native_blockers'])
        with self.assertRaisesRegex(ValueError,'working_folder_moved'):
            run('native',job=r['job'],plan_sha256=r['plan_sha256'],action='launch',allow_isolated_launch=True)
        self.launch.assert_not_called()

    def test_project_identity(self):
        self.begin()
        c=self.j['clone']
        for name in ['Cubase Pro 工程 - '+c.stem,'Cubase Pro Project - '+c.name,'Cubase Pro - '+c.stem]:
            self.assertTrue(n.host.project_title(name,c))
            self.assertFalse(n.host.project_title(name+'*',c))
        self.assertFalse(n.host.project_title('MixConsole - '+c.stem,c))
        self.assertFalse(n.host.project_title('Cubase Pro 工程 - '+c.stem+'2',c))
        with patch.object(n,'_config',return_value={}):
            with self.assertRaisesRegex(ValueError,'adapter or port'):self.op('export')
        self.assertEqual(self.cmd()['dialogCalls'],[])

    def test_readonly_dialog_handoff(self):
        self.begin()
        self.cmd(locators=['0:00:00:06','0:00:05:18','时码'])
        r=self.op('open_dialog')
        self.assertEqual(r['state'],'dialog_only')
        self.assertEqual(r['transport_display']['left2'],['0:00:00:06','时码'])
        self.assertFalse(r['export_requested'] or r['locator_samples_verified'] or r['file_verified'])
        self.assertIsNone(r['transport_samples'])
        self.assertEqual(self.op_status()['state'],'dialog_only')
        for act in ('open_dialog','review','export','launch','collect'):
            with self.assertRaises(ValueError):self.op(act)
        self.button.assert_not_called()
        self.assertEqual(self.cmd()['dialogCalls'],['Export Audio Mixdown'])
        run('cancel',job=self.kw['job'])
        self.guard()

    def test_one_project_in_host_frame(self):
        self.begin()
        c=self.j['clone']
        titles=['Cubase Pro 工程 - '+c.stem, 'MixConsole - '+c.stem, 'Cubase Pro']
        self.assertTrue(n.host.only_project(titles,c))
        for other in ['Cubase Pro 工程 - OTHER','导出音频缩混','Cubase Pro 工程 - '+c.stem+'*',titles[0]]:
            self.assertFalse(n.host.only_project(titles+[other],c))
        self.assertFalse(n.host.only_project(titles[1:],c))

    def test_busy_refusal(self):
        self.found.add(13532)
        with self.assertRaisesRegex(ValueError,'in use'):self.begin()
        self.assertEqual(self.cmd()['dialogCalls'],[])
        self.launch.assert_not_called()
        self.assertEqual(list(self.tmp.glob('QQD-*')),[])

    def test_stale_and_missing_permission(self):
        with self.assertRaises(ValueError):self.op('launch')
        self.cpr.write_bytes(set_cycle(sample(),0,2))
        with self.assertRaises(ValueError):self.begin()
        self.launch.assert_not_called()

    def test_bus(self):
        b=self.request['saved_bus']
        self.assertEqual(b['status'],'matched')
        self.assertTrue(b['stereo'])
        r=run('preflight',**self.args,required_last_insert='Limiter')
        self.assertFalse(r['ready'])
        r=run('preflight',**dict(self.args,bus='Other'))
        self.assertIn('saved_bus_missing',r['native_blockers'])
        self.assertIn('requires_saved_CPR',run('preflight',**dict(self.args,state='live',
            left_seconds=0,right_seconds=1))['native_blockers'])

    def test_two_sample_rulers(self):
        clock={'left':['0','Samples'], 'right':['48000','Samples'],
               'left2':['0','采样'], 'right2':['48000','采样']}
        plan=self.j['plan']
        self.assertEqual(n._match_range(clock,plan,48000),[0,48000])
        clock['right2'][0]='48001'
        with self.assertRaises(ValueError):n._match_range(clock,plan,48000)

    def test_unconfirmed_ruler(self):
        self.begin()
        for pair in [[0,48000,'Timecode'],[0,48001,'Samples']]:
            self.cmd(locators=pair)
            with self.assertRaises(ValueError):self.op('export')
        self.cmd(playing=1)
        with self.assertRaises(ValueError):self.op('export')
        self.assertEqual(self.cmd()['dialogCalls'],[])
        self.button.assert_not_called()

    def test_ticket_is_single_use(self):
        self.begin()
        ticket=n._probe(self.j)
        def dispatch():
            return n.bridge.exchange(self.j['cfg'],dict(ticket,action='mixdownDialog'))
        self.cmd(locators=[0,48000])
        with self.assertRaises(ValueError):dispatch()
        ticket=n._probe(self.j)
        self.assertEqual(dispatch()['requested'],'export_dialog')
        with self.assertRaises(ValueError):dispatch()
        self.assertEqual(self.cmd()['dialogCalls'],['Export Audio Mixdown'])

    def test_review_changed(self):
        self.begin()
        self.snap=dict(available=False,reason='queue_visible')
        self.assertEqual(self.op('export')['state'],'opening')
        self.assertEqual(self.op('review')['reason'],'queue_visible')
        self.assertEqual(self.cmd()['dialogCalls'],['Export Audio Mixdown'])
        self.snap=dict(available=True,pid=self.pid,fingerprint='ok')
        self.cmd(select={'title':'Changed'})
        with self.assertRaises(ValueError):self.op('review')
        self.assertTrue(all(len(x.args)==1 for x in self.button.call_args_list))

    def test_unknown_no_retry(self):
        self.begin()
        self.button.side_effect=[self.snap,TimeoutError()]
        self.assertEqual(self.op('export')['state'],'invocation_unknown')
        for op in ('collect','review','export'):
            with self.assertRaises(ValueError):self.op(op)
        self.assertEqual(self.button.call_count,2)

    def test_cancel(self):
        self.begin()
        result=run('cancel',job=self.kw['job'])
        self.assertFalse(result['host_cancelled'])
        with self.assertRaises(ValueError):self.op('export')
        self.button.assert_not_called()
        self.guard()

    def test_collision_or_mutation(self):
        self.begin()
        self.op('export')
        sf.write(self.j['stage'],self.pcm,48000,subtype='PCM_24')
        self.op_status()
        self.j['since']-=3
        self.output.write_bytes(b'existing')
        with self.assertRaises(ValueError):self.op('collect')
        self.assertEqual(self.output.read_bytes(),b'existing')
        self.guard()

    def test_single_controls(self):
        self.begin()
        p=n._stage_plan(self.j)
        f=Path(p['output'])
        def c(text='',value='',sel=False,kind='ControlType.Edit'):
            return dict(text=text,value=value,selected=sel,kind=kind,enabled=True)
        rows=[c('Single',sel=True),c('Stereo Out',sel=True),c('Locators',sel=True),
              c('Export Audio',kind='ControlType.Button'),c('Real-Time Export','Off'),
              c(value='Interleaved'),c(value='48 kHz'),c(value='24 bit'),c(value='Wave'),
              c(value='Do Nothing'),c(value=str(f.parent)),c(value=f.stem),c(f.name)]
        snap=dict(title='Export Audio Mixdown',owner='Cubase Pro - '+self.j['clone'].name,
                  pid=self.pid,controls=rows)
        self.assertIsNone(dialog.eligible(p,snap))
        self.assertIsNone(dialog.isolated_reason(p,snap))
        for v in ('MP3','44.1 kHz','16 bit','Split Channels','Import Into Project',str(f.parent/'other')):
            self.assertIsNotNone(dialog.isolated_reason(p,dict(snap,controls=rows+[c(value=v)])))
        for other in (dict(snap,pid=234),dict(snap,controls=rows[:-1]),
                dict(snap,controls=rows+[c('Start Queue Export')]),dict(snap,document_modified=True),
                dict(snap,controls=rows+[c('多个',sel=True)]),dict(snap,controls=rows+[rows[1]])):
            self.assertIsNotNone(dialog.isolated_reason(p,other))


    def single(self,dedicated=False):
        import mixdown_window as window
        self.dialog=dict(pid=self.pid,window=154,width=969,height=817,scope='foreground_local_change_check',
                         fingerprint='1'*64,queue_collapsed=True,active_name_checked=True)
        self.j['saved_bus']['mixdown_directory']=str(self.tmp/'Mixdown')
        self.reader=self.stack.enter_context(patch.object(window,'inspect',return_value=self.dialog))
        if dedicated:
            import mixdown_adapter as adapter
            self.stack.enter_context(patch.object(n.host,'executable',return_value=self.tmp/'Cubase14.exe'))
            script=n.bridge.documents()/'Steinberg/Cubase/MIDI Remote/Driver Scripts/Local/Qing Audio'/adapter.MODEL/adapter.NAME
            self.assertFalse(self.op('check',adapter='dedicated')['can_attempt_launch'])
            self.assertFalse(script.exists())
            script.parent.mkdir(parents=True)
            script.write_text(adapter.template(),'utf8')
            self.cfg=adapter.CFG.copy()
            self.cmd(init=dict(script=str(script),config=self.cfg,modern=True,app='Cubase',version='14.0.41',mixdown=True))
            self.assertTrue(self.op('check',adapter='dedicated')['can_attempt_launch'])
            self.op('launch',adapter='dedicated',allow_isolated_launch=True,mixdown_directory=str(self.tmp/'Mixdown'))
        else:self.begin()
        self.assertEqual(self.op('prepare_single')['state'],'single_open')
        info=self.op('review_single')
        self.assertTrue(info['locator_samples_verified'])
        self.assertFalse(info['queue_verified_by_host'])
        self.assertFalse(info['automatic_settings_readback'])
        self.assertEqual(self.cmd()['dialogCalls'],['Export Audio Mixdown'])
        return dict(review_sha256=info['review_sha256'],checks=dict.fromkeys(info['checks_required'],True))

    def test_checked_single_end_to_end(self):
        kw=self.single()
        self.assertTrue(self.op('submit_single',**kw)['host_command_acknowledged'])
        for act in ('submit_single','review_single','prepare_single','review','export'):
            with self.assertRaises(ValueError):self.op(act,**(kw if act=='submit_single' else {}))
        self.assertEqual(self.op('collect')['file_state'],'waiting_for_file')
        sf.write(self.j['stage'],self.pcm,48000,subtype='PCM_24')
        ref=self.tmp/'manual.wav'
        sf.write(ref,self.pcm,48000,subtype='PCM_24')
        self.op_status()
        self.j['since']-=3
        r=self.op('collect',reference=str(ref))
        self.assertEqual(r['state'],'verified_file')
        self.assertTrue(r['comparison']['identical'])
        self.assertFalse(r['live_limiter_verified'] or r['headless'] or r['queue_command_sent'])
        self.assertEqual(self.cmd()['dialogCalls'],['Export Audio Mixdown','Perform Audio Export'])
        self.button.assert_not_called()
        self.guard()

    def test_dedicated_mapping(self):
        kw=self.single(dedicated=True)
        self.assertEqual(self.op('submit_single',**kw)['state'],'submitted')
        self.assertEqual(self.cmd()['dialogCalls'],['Export Audio Mixdown','Perform Audio Export'])
        self.guard()

    def test_name_and_queue_conditions(self):
        kw=self.single()
        for key in ('no_queue_jobs','exact_name','queue_collapsed','staging_preview'):
            with self.assertRaises(ValueError):self.op('submit_single',**dict(kw,checks=dict(kw['checks'],**{key:False})))
        with self.assertRaises(ValueError):self.op('submit_single',**dict(kw,review_sha256='8'*64))
        self.reader.return_value=dict(self.dialog,fingerprint='2'*64)
        with self.assertRaises(ValueError):self.op('submit_single',**kw)
        with self.assertRaises(ValueError):self.op('submit_single',**kw)
        self.assertEqual(self.cmd()['dialogCalls'],['Export Audio Mixdown'])

    def test_multiple_outputs(self):
        self.begin()
        self.j['saved_bus']['mixdown_directory']=str(self.tmp/'Mixdown')
        self.cmd(bus=[1,'Other'])
        with self.assertRaises(ValueError):self.op('prepare_single')
        self.assertFalse(self.cmd()['dialogCalls'])

    def test_directory_mismatch(self):
        self.j['saved_bus']['mixdown_directory']=str(self.tmp/'Mixdown')
        self.assertFalse(self.op('check',mixdown_directory=str(self.tmp))['can_attempt_launch'])
        with self.assertRaises(ValueError):
            self.op('launch',allow_isolated_launch=True,mixdown_directory=str(self.tmp))
        self.launch.assert_not_called()

    def test_extra_file(self):
        kw=self.single()
        (self.tmp/'Mixdown/another.wav').touch()
        with self.assertRaises(ValueError):self.op('submit_single',**kw)
        self.assertEqual(self.cmd()['dialogCalls'],['Export Audio Mixdown'])

    def test_output_changed(self):
        kw=self.single()
        self.cmd(bus=[0,'Second'])
        with self.assertRaises(ValueError):self.op('submit_single',**kw)
        self.assertEqual(self.cmd()['dialogCalls'],['Export Audio Mixdown'])

    def test_prepared_stale(self):
        kw=self.single()
        self.j['reviewed_at']-=46
        with self.assertRaises(ValueError):self.op('submit_single',**kw)
        self.assertEqual(self.cmd()['dialogCalls'],['Export Audio Mixdown'])

    def test_ambiguous_receipt(self):
        kw=self.single()
        real=n.bridge.exchange
        def timeout(cfg,q):
            result=real(cfg,q)
            if q['action']=='mixdownSingle':raise TimeoutError('Lost ACK')
            return result
        with patch.object(n.bridge,'exchange',side_effect=timeout):
            self.assertEqual(self.op('submit_single',**kw)['state'],'invocation_unknown')
        with self.assertRaises(ValueError):self.op('submit_single',**kw)
        self.assertEqual(self.op('collect')['file_state'],'waiting_for_file')
        self.assertEqual(self.cmd()['dialogCalls'],['Export Audio Mixdown','Perform Audio Export'])

    def test_mac_window(self):
        import mixdown_window as watch
        with patch.object(watch,'sys',SimpleNamespace(platform='darwin')):
            self.assertEqual(watch.inspect({'isolated_pid':self.pid}),self.snap)
            self.snap=dict(self.snap,pid=0)
            with self.assertRaises(ValueError):watch.inspect({'isolated_pid':self.pid})
            self.snap=dict(available=False,reason='accessibility_not_authorized')
            with self.assertRaises(ValueError):watch.inspect({'isolated_pid':self.pid})
        self.assertTrue(all(len(call.args)==1 for call in self.button.call_args_list))

    def test_zh_windows_profile(self):
        import mixdown_window as watch
        watch.check_layout((969,817),['985','856'],watch.PROFILE)
        for key in watch.PROFILE:
            with self.assertRaises(ValueError):
                watch.check_layout((969,817),['985','856'],dict(watch.PROFILE,**{key:'changed'}))
        with self.assertRaises(ValueError):watch.check_layout((800,600),['985','856'],watch.PROFILE)

if __name__=='__main__':unittest.main()

