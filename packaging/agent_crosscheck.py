"""Self-contained, local Agent check. Only use the verified synthetic input set."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import re
import subprocess
import sys
import time
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED
from secrets import token_hex

import compare_smf as smf
import project_check as pc

INPUTS = {'A.mid': '##MID##', 'B.dawproject': '##EXCHANGE##'}
VERSION = re.compile(r'[0-9]{1,3}(?:\.[0-9]{1,5}){1,3}')

def system():
    osname = pc.choice(platform.system(),'Darwin Windows Linux')
    arch = pc.choice(platform.machine().lower(),'amd64 arm64 aarch64 x86_64')
    version = platform.mac_ver()[0] if osname=='Darwin' else platform.version() if osname=='Windows' else ''
    return dict(system=osname, cpu=arch, os_version=version if VERSION.fullmatch(version) else None)

def copy_sample(root, name, work):
    if root.is_file():
        with ZipFile(root) as z:
            if z.namelist().count(name)!=1 or z.getinfo(name).file_size>1024*1024:
                raise ValueError()
            payload=z.read(name)
    else:
        original=root/name
        if original.is_symlink() or not original.is_file() or original.stat().st_size>1024*1024:
            raise ValueError()
        payload=original.read_bytes()
    if hashlib.sha256(payload).hexdigest()!=INPUTS[name]:
        raise ValueError()
    target=work/name
    with target.open('xb') as f:f.write(payload)
    return target

def compare(path, ref):
    if not path.is_file() or path.is_symlink():
        return dict(status='not_tested')
    try:
        from collections import Counter
        result=smf.compare(path,reference=ref)
        # A channel change can appear as one missing event and one extra event.
        # Keep the strict result and test this explanation separately.
        if result['event_sets_match']:
            result['notes_equal_ignoring_channel']=True
        else:
            def no_channel(p):
                _,tracks=smf.parse(p)
                return Counter((kind,tick,key,value) for track in tracks
                               for kind,tick,channel,key,value in track if kind in ('on','off'))
            result['notes_equal_ignoring_channel']=no_channel(path)==no_channel(ref)
        return result
    except (ValueError,OSError,OverflowError):
        return dict(status='unavailable')

def read_saved(cli,path,ref):
    if not path.is_file() or path.is_symlink():
        return dict(status='not_tested')
    if cli is None:
        return dict(status='no_cli')
    try:
        r=pc.check(cli,[ref,path])
        return dict(status=r['comparison_stats']['status'],mode=r['mode'],counts=r['comparison_stats'],
                    comparison=r['comparison'])
    except (ValueError,TypeError,KeyError,OSError,subprocess.SubprocessError):
        return dict(status='unavailable')

class ConversionBusy(Exception):
    pass

def convert(cli,source,fmt,dest):
    dest.mkdir()
    request=json.dumps(dict(op='transfer',source=str(source),format=fmt,output_dir=str(dest))).encode()
    for delay in (0,1,2):
        if delay:time.sleep(delay)
        proc=subprocess.run([str(cli),'--project-api','-'],input=request,capture_output=True,timeout=150)
        ans=json.loads(proc.stdout)
        if not isinstance(ans,dict):raise ValueError()
        if '另一个工程正在转换' in str(ans.get('error','')) and not any(dest.iterdir()):
            continue
        if proc.returncode or ans.get('error'):raise ValueError()
        break
    else:
        raise ConversionBusy()
    data=ans.get('result',{})
    if not isinstance(data,dict) or not isinstance(data.get('project'),str):
        raise ValueError()
    path=Path(data['project'])
    if path.is_symlink() or not path.is_file() or path.suffix.lower()!='.'+fmt or not path.resolve().is_relative_to(dest.resolve()):
        raise ValueError()
    return path

def offline(cli,src,ref,dest):
    r=dict(status='not_tested',saved_cpr=dict(status='not_tested'),midi=dict(status='not_tested'))
    if cli is None:return r
    try:
        r['stage']='to_cpr'
        cpr=convert(cli,src,'cpr',dest/'saved')
        r['saved_cpr']=read_saved(cli,cpr,ref)
        r['stage']='back_to_midi'
        midi=convert(cli,cpr,'mid',dest/'export')
        r['stage']='compare'
        r['midi']=compare(midi,ref)
        r['status']='completed' if r['midi']['status']=='read' and r['saved_cpr']['status']=='read' else 'partial'
    except ConversionBusy:
        r['status']='busy'
    except subprocess.TimeoutExpired:
        r['status']='timeout'
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):
        r['status']='unavailable'
    return r

def native(cli,args,ref):
    if args.native_dir is None:return dict(status='not_tested')
    root=args.native_dir.expanduser()
    if not root.is_dir() or root.is_symlink():
        return dict(status='unavailable')
    result=dict(status='not_tested',source='provided_test_outputs',cubase_version=args.cubase_version)
    states=[]
    for letter in ('A','B'):
        stem=letter+'1'
        row=dict(midi=compare(root/(stem+'.mid'),ref),saved_cpr=read_saved(cli,root/(stem+'.cpr'),ref))
        result[letter]=row
        states.extend([row['midi']['status'],row['saved_cpr']['status']])
    if all(s=='read' for s in states):result['status']='read'
    elif any(s!='not_tested' for s in states):result['status']='partial'
    return result

def run(args,work):
    report=dict(scope='synthetic_midi_cc_only',environment=system(),started_cubase=False,
                playback_verified=False,inputs='unavailable',cli=dict(status='not_tested'),
                offline={},native=dict(status='not_tested'))
    try:
        root=Path(sys.argv[0]).resolve(strict=True)
        a,b=[copy_sample(root,n,work) for n in INPUTS]
        raw=compare(a,a)
        if not raw.get('event_sets_match') or raw['cc']['observed']!=6872 or raw['on']['observed']!=2856:
            return report
        report.update(inputs='matched_verified_pair',expected=dict(notes=2856,cc=6872,
                      cc_by_controller=raw['cc_by_controller'],tracks=raw['active_midi_tracks']))
    except (OSError,KeyError,ValueError,OverflowError):
        return report
    cli=None
    report['cli']['status']='skipped' if args.samples_only else 'not_found'
    if not args.samples_only:
        try:
            candidate=pc.find_cli(args.cli)
            if candidate.name not in ('QQ Daddy CLI.exe','QQ Daddy CLI') or not candidate.is_file():
                raise ValueError()
            report['cli']['status']='unavailable'
            meta=pc.check(candidate,[a])
            if meta['source_stats']['status'] in ('read','partial'):
                cli=candidate
                report['cli']=dict(status='read',version=meta['version'],edition=meta['edition'],
                                  baseline=meta['source_stats'])
        except (ValueError,KeyError,OSError,TypeError,subprocess.SubprocessError):
            pass
    for route,sample in (('A',a),('B',b)):
        dest=work/route
        dest.mkdir()
        blocked=any(r['status'] in ('busy','timeout') for r in report['offline'].values())
        report['offline'][route]=offline(None if blocked else cli,sample,a,dest)
    report['native']=native(cli,args,a)
    return report

def summary(r):
    lines=['QQ Daddy · Cubase 工程迁徙复测','']
    if r['inputs']!='matched_verified_pair':
        return '\n'.join(lines+['原始样例缺失、损坏或与测试基准不同。未执行转换，不据此判断软件故障。'])
    lines.append('两份合成输入校验通过。基准为 21 条有效轨道、2,856 个音符和 6,872 个 CC。')
    cli=r['cli']
    if cli['status']=='read':
        lines.append('QQ Daddy CLI 版本为 '+cli['version']+'。')
        base=cli['baseline']
        if base['status']=='read' and base['cc'] is not None and base['notes'] is not None:
            lines.append('转换前直接读取 A.mid 得到 %d 个音符、%d 个 CC。'%(base['notes'],base['cc']))
    else:
        lines.append({'skipped':'本轮只检查样例。','not_found':'未找到可用的 QQ Daddy CLI。'}.get(cli['status'],'QQ Daddy CLI 未返回可用的样例读数。'))
    def row(tag,x):
        c=x['saved_cpr']
        m=x['midi']
        lines.append(tag)
        if c.get('counts'):
            a=c['counts']
            count=lambda key:str(a[key]) if a[key] is not None else '未知'
            lines.append('  CPR 读到 '+count('notes')+' 个音符和 '+count('cc')+' 个 CC。'+
                         ('存在读取警告。' if c['status']=='partial' else ''))
        else:
            lines.append('  CPR 没有有效读数。')
        if m['status']=='read':
            lines.append('  导出 MIDI 有 %d 个音符、%d 个 CC。'%(m['on']['observed'],m['cc']['observed']))
            if m['event_sets_match']:
                lines.append('  音符与 CC 逐事件一致。'+('轨道分布一致。' if m['track_groups_match_ignoring_order'] else '轨道分布有变化。'))
            else:
                if m['notes_equal_ignoring_channel']:
                    if any(m[k]['missing'] or m[k]['extra'] for k in ('on','off')):
                        lines.append('  音符总数一致。计入通道时有差异，忽略通道后音符起止、音高与力度一致。')
                    else:lines.append('  音符起止、音高、力度和通道一致。')
                else:
                    lines.append('  音符起点少 %d、多 %d，终点少 %d、多 %d。'%tuple(
                        m[k][field] for k in ('on','off') for field in ('missing','extra')))
                if m['cc']['missing'] or m['cc']['extra']:
                    lines.append('  CC 少 %d 个、多 %d 个。'%(m['cc']['missing'],m['cc']['extra']))
                else:lines.append('  CC 逐事件一致。')
        else:
            lines.append('  没有可比较的导出 MIDI。')
        if x.get('status')=='busy':
            lines.append('  QQ Daddy 有其他工程正在转换，短暂等待后仍忙，本步骤未测。')
        if x.get('status') in ('unavailable','timeout'):
            step={'to_cpr':'转成 CPR','back_to_midi':'从 CPR 转回 MIDI','compare':'比较 MIDI'}[x['stage']]
            lines.append('  未完成步骤为“'+step+'”。'+('本次调用超时。' if x['status']=='timeout' else ''))
    lines+=['','一、QQ Daddy 后台文件转换']
    if cli['status']=='read':
        row('A　标准 MIDI → CPR → MIDI',r['offline']['A'])
        row('B　DAWproject → CPR → MIDI',r['offline']['B'])
    else:
        lines.append('没有执行 QQ Daddy 转换。')
    lines+=['','二、Cubase 原生导入']
    if r['native']['status'] in ('read','partial'):
        lines.append('仅检查另外提供的宿主样本，脚本没有操作 Cubase。')
        row('A　标准 MIDI 路线',r['native']['A'])
        row('B　DAWproject 路线',r['native']['B'])
    else:
        lines.append('未取得本次原生导入结果，Cubase 原生导入未验证。')
    lines+=['','计数相同仍可能有不同的时间、通道或值。缺少读数表示未知。','未验证音源发声、自动化或混音。报告仅保存在本机。']
    return '\n'.join(lines)+'\n'

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,help='Writable local directory for a new result ZIP')
    group=parser.add_mutually_exclusive_group()
    group.add_argument('--samples-only',action='store_true')
    group.add_argument('--cli',help='Trusted QQ Daddy CLI executable')
    parser.add_argument('--native-dir',type=Path,help='Explicit synthetic DAW export directory')
    parser.add_argument('--cubase-version')
    args=parser.parse_args()
    if args.cubase_version and (not args.native_dir or not VERSION.fullmatch(args.cubase_version)):
        parser.error('Use a numeric Cubase version with --native-dir.')
    out=(args.out or Path(sys.argv[0]).resolve().parent).expanduser().resolve()
    out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='qd-test-',dir=out) as scratch:
        report=run(args,Path(scratch))
    dest=out/('QQ Daddy 复测结果-'+token_hex(4)+'.zip')
    payload=json.dumps(report,ensure_ascii=False,indent=2).encode('utf8')
    with ZipFile(dest,'x',compression=ZIP_DEFLATED) as z:
        z.writestr('结论.txt',summary(report).encode('utf-8-sig'))
        z.writestr('report.json',payload)
    with ZipFile(dest) as z:
        if z.testzip() or z.read('report.json')!=payload:
            raise ValueError('Report verification failed')
    print(json.dumps(dict(report=str(dest),inputs=report['inputs'],cli=report['cli']['status'],native=report['native']['status'])))
    return 0 if report['inputs']=='matched_verified_pair' else 2

if __name__=='__main__':
    sys.exit(main())

