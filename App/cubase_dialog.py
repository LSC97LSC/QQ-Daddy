"""Optional Windows and macOS foreground adapter. One invocation, no focus changes or input emulation.

The foreground operator must confirm the exact project path, mix, locator times and
options. A window title is not evidence of a project path or its dirty flag.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

# Fixed UI Automation code. All values, including file names, are data. We ask for
# the selected and visible controls only. Missing accessibility means manual export.
_SCRIPT = r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
Add-Type -TypeDefinition @'
using System;
using System.Text;
using System.Runtime.InteropServices;
public static class QdDialog {
 [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
 [DllImport("user32.dll")] public static extern IntPtr GetWindow(IntPtr w,int cmd);
 [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr h,StringBuilder s,int n);
 public static string Title(IntPtr w) {var b=new StringBuilder(1024); GetWindowText(w,b,b.Capacity); return b.ToString();}
}
'@
$ae=[System.Windows.Automation.AutomationElement]
$hwnd=[QdDialog]::GetForegroundWindow()
$root=$ae::FromHandle($hwnd)
$proc=Get-Process -Id $root.Current.ProcessId
if($proc.Name -ne 'Cubase14'){throw 'not_cubase'}
$owner=[QdDialog]::GetWindow($hwnd,4)
if($owner -eq [IntPtr]::Zero -or $ae::FromHandle($owner).Current.ProcessId -ne $proc.Id){throw 'unbound'}
function Read-MixdownControls {
 $nodes=$root.FindAll([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.Condition]::TrueCondition)
 if($nodes.Count -gt 1800){throw 'ambiguous'}
 $entries=@()
 $script:button=$null
 foreach($n in $nodes){
    $c=$n.Current
    if($c.IsOffscreen -or $c.IsPassword){continue}
    $kind=$c.ControlType.ProgrammaticName
    $name=$c.Name
    $selected=$false
    $v=''
    $pat=$null
    if($n.TryGetCurrentPattern([Windows.Automation.SelectionItemPattern]::Pattern,[ref]$pat)){$selected=$pat.Current.IsSelected}
    if($n.TryGetCurrentPattern([Windows.Automation.TogglePattern]::Pattern,[ref]$pat)){
       $v=$pat.Current.ToggleState.ToString()
       if($v -eq 'On'){$selected=$true}
    }
    if($n.TryGetCurrentPattern([Windows.Automation.ValuePattern]::Pattern,[ref]$pat)){$v=$pat.Current.Value}
    if($kind -eq 'ControlType.Button' -and $c.IsEnabled -and $name -in @('Export Audio','导出音频')){
       if($script:button){throw 'ambiguous'}
       $script:button=$n
    }
    $entries+=,[ordered]@{id=($n.GetRuntimeId() -join '.');kind=$kind;text=$name;value=$v;selected=$selected;enabled=$c.IsEnabled}
 }
 if(-not $script:button){throw 'no button'}
 $snap=[ordered]@{pid=$proc.Id;start=$proc.StartTime.Ticks.ToString();window=$hwnd.ToInt64();title=[QdDialog]::Title($hwnd);owner=[QdDialog]::Title($owner);controls=$entries}
 return ($snap|ConvertTo-Json -Depth 5 -Compress)
}
$json=Read-MixdownControls
if([QdDialog]::GetForegroundWindow() -ne $hwnd){throw 'focus'}
$line=[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($json))
[Console]::WriteLine($line)
[Console]::Out.Flush()
if([Console]::ReadLine() -ceq 'invoke-once'){
  if((Read-MixdownControls) -cne $json){throw 'stale'}
  $call=$script:button.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern)
  if([QdDialog]::GetForegroundWindow() -ne $hwnd -or [QdDialog]::GetWindow($hwnd,4) -ne $owner -or -not $script:button.Current.IsEnabled){throw 'focus'}
  $call.Invoke()
  [Console]::WriteLine('invoked')
}
"""


def eligible(plan,snapshot):
    if snapshot['title'] not in ('Export Audio Mixdown','导出音频缩混','音频缩混'):
        return 'not_export_dialog'
    project=Path(plan['source'])
    if not any(snapshot['owner'].endswith(' - '+n) for n in (project.name,project.stem,str(project))):
        return 'project_owner_unconfirmed'
    controls=snapshot['controls']
    if any('queue' in c['text'].casefold() or '队列' in c['text'] for c in controls
           if c['kind']=='ControlType.Button' and c['text'] not in ('Export Queue','导出队列')):
        return 'queue_visible'
    selected={c['text'] for c in controls if c['selected']}
    values={c['value'] for c in controls if c['kind'] in ('ControlType.Edit','ControlType.ComboBox')}
    path=Path(plan['output'])
    if not (str(path) in values or (str(path.parent) in values and (path.stem in values or path.name in values))):
        return 'path_unconfirmed'
    if not ({'Single','单个','单一'} & selected and {'Locators','定位器','定位点'} & selected
            and plan['bus'] in selected):
        return 'selection_unconfirmed'
    rt=[c['value'] for c in controls if c['text'] in ('Real-Time Export','Real Time Export','实时导出')]
    if rt!=['On' if plan['realtime'] else 'Off']:
        return 'realtime_unconfirmed'
    if not ({'Interleaved','交错','交织'} & (values|selected)):
        return 'channels_unconfirmed'
    choices={x.strip().casefold().replace(' ','') for x in (values|selected)}
    rate=plan['sample_rate']
    if not ({str(rate),str(rate)+'hz',format(rate/1000,'g')+'khz'} & choices):
        return 'rate_unconfirmed'
    if plan['encoding']=='MP3_320':
        if not ({'mp3','mpeg1layer3','mpeg-1layer3','mpeg1layeriii','mpeg-1layeriii'} & choices and
                {'320kbps','320kbit/s','320kb/s'} & choices):
            return 'codec_unconfirmed'
    else:
        bits={'PCM_16':{'16bit','16-bit','16位'},'PCM_24':{'24bit','24-bit','24位'},
              'FLOAT':{'32bitfloat','32-bitfloat','32位浮点'}}[plan['encoding']]
        if not ({'wav','wave','wavefile','wave文件'} & choices and bits & choices):
            return 'codec_unconfirmed'
    if not ({'donothing','不执行操作','无操作','什么也不做'} & choices):
        return 'post_action_unconfirmed'
    return None


def inspect_or_invoke(plan,expected=None):
    import queue
    import threading
    if sys.platform=='darwin':
        worker=Path(getattr(sys,'_MEIPASS',Path(__file__).parent))/'instrument_host/QQDaddyCubaseAX'
        if not worker.is_file():
            return dict(available=False,reason='accessibility_helper_missing',invocation='none')
        command=[str(worker),'--inspect']
    elif sys.platform=='win32':
        import ctypes
        folder=ctypes.create_unicode_buffer(32768)
        if not ctypes.windll.kernel32.GetSystemDirectoryW(folder,len(folder)):
            return dict(available=False,reason='system_unavailable',invocation='none')
        ps=Path(folder.value)/'WindowsPowerShell/v1.0/powershell.exe'
        command=[str(ps),'-NoLogo','-NoProfile','-NonInteractive','-Command',_SCRIPT]
    else:
        return dict(available=False,reason='unsupported_platform',invocation='none')
    result=dict(available=False,reason='unreadable_or_unfocused',invocation='none')
    p=None
    try:
        p=subprocess.Popen(command,
                           stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                           creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        lines=queue.Queue(1)
        def receive():
            lines.put(p.stdout.readline(1<<20))
        reader=threading.Thread(target=receive,daemon=True)
        reader.start()
        line=lines.get(timeout=9)
        if not line.endswith(b'\n'):
            if sys.platform=='darwin' and not line:
                code=p.wait(timeout=1)
                reason={10:'accessibility_not_authorized',11:'cubase14_not_frontmost',
                        12:'export_controls_unconfirmed'}.get(code)
                if reason:return dict(result,reason=reason)
            return result
        raw=base64.b64decode(line.strip(),validate=True)
        snap=json.loads(raw)
        if sys.platform=='darwin':
            if snap.get('document'):
                from urllib.parse import urlsplit,unquote
                doc=urlsplit(snap['document'])
                if (doc.scheme not in ('','file') or doc.netloc not in ('','localhost')
                        or Path(unquote(doc.path)).resolve()!=Path(plan['source']).resolve()):
                    return dict(result,reason='project_path_changed')
            if snap.get('owner') in (Path(plan['source']).name,Path(plan['source']).stem):
                snap['owner']='Cubase - '+snap['owner']
        reason=eligible(plan,snap)
        if reason:
            return dict(result,reason=reason)
        token=dict(available=True,pid=snap['pid'],window=snap['window'],
                   fingerprint=hashlib.sha256(raw).hexdigest(),scope='foreground_accessible_controls')
        if expected is None:
            return token
        if expected!=token or os.path.lexists(plan['output']):
            return dict(result,reason='changed_since_review')
        result=dict(invocation='unknown',reason='check_host_do_not_repeat')
        from mcp_mixdown import check_plan
        check_plan(plan)
        p.stdin.write(b'invoke-once\n')
        p.stdin.flush()
        p.wait(timeout=8)
        if p.returncode==0 and p.stdout.readline(32).strip()==b'invoked':
            return dict(invocation='requested')
        return result
    except (OSError,KeyError,ValueError,subprocess.TimeoutExpired,queue.Empty):
        return result
    finally:
        if p is not None:
            if p.poll() is None:
                p.kill()
            p.wait()
            p.stdin.close()
            p.stdout.close()

