"""Allowlisted, aggregate-only diagnostics. Never return project text or exception text."""
from collections import Counter
from pathlib import Path
import platform
import tempfile


def category(error):
    s = str(error).lower()
    for phrase, tag in (('pattern','pattern_steps'),('warp scale','warp_layout'),('decode','text_encoding'),('unicode','text_encoding'),
                        ('midi','midi_layout'),('sampler','sampler_layout'),('timebase','timebase'),
                        ('permission','permission'),('audio','audio_layout'),('channel','channel_layout'),
                        ('automation','automation_layout'),('unsupported','unsupported_layout'),
                        ('changed','changed_during_read')):
        if phrase in s:
            return tag
    if isinstance(error,OSError):
        return 'file_access'
    return 'unrecognized_layout'


def _target(raw):
    if not isinstance(raw,str) or not raw or '\0' in raw or raw.replace('\\','/').startswith('//'):
        raise ValueError('Choose an absolute local project file')
    p=Path(raw)
    if not p.is_absolute() or p.suffix.lower() not in ('.cpr','.npr','.mid','.midi','.dawproject'):
        raise ValueError('Use a local CPR, NPR, MIDI or DAWproject')
    return p


def _summarize(p):
    from convert_project import sha
    ext = p.suffix.lower()
    fmt = 'mid' if ext=='.midi' else ext[1:]
    state = dict(format=fmt, status='unavailable', notes=None, cc=None,
                 cc_by_controller=None, gap_count=None, layout='not_applicable')
    problems=Counter()
    def issue(exception):
        problems[category(exception)]+=1
    try:
        if p.is_symlink() or not p.is_file():
            raise OSError('file unavailable')
        if ext=='.dawproject':
            from migration_in import Session
            before=sha(p)
            with tempfile.TemporaryDirectory(prefix='qd-inspect-') as scratch:
                session=Session(p,Path(scratch))
                session.inspect_only=True
                session.read()
                notes=sum(len(t.get('notes',())) for t in session.rows.values())
                cc=Counter(c['controller'] for t in session.rows.values() for c in t.get('cc',()))
                if session.skipped_cc:
                    problems['unmapped_controller_points']=session.skipped_cc
                state['reader_warnings']=len(session.warnings)
                gaps=None
        else:
            from project_api import index
            idx=index(p)
            before=idx.sha
            notes=sum(r.kind=='note' for r in idx.rows.values())
            cc=Counter(r.values['controller'] for r in idx.rows.values() if r.kind=='cc')
            if ext in ('.cpr','.npr'):
                state['patterns']=sum(r.kind=='pattern' for r in idx.rows.values())
            gaps=len(idx.gaps)
            for msg in idx.gaps:
                issue(msg)
            escaped=sum('_text_encoding_warning' in r.values for r in idx.rows.values())
            if escaped: problems['escaped_text']=escaped
            if ext in ('.cpr','.npr'):
                from native_archive_graph import ArchiveGraph
                from native_events import Arrangement
                state['layout']='unconfirmed'
                try:
                    with Arrangement(p) as a:
                        graph=ArchiveGraph(a)
                        state['layout']='round_trip' if not graph.legacy_midi_sizes else 'legacy_midi_lengths'
                except Exception as exc:
                    issue(exc)
        if not before or sha(p)!=before:
            raise ValueError('changed during read')
        if any(type(k) is not int or not 0<=k<=127 for k in cc):
            raise ValueError('Unsupported controller')
        state.update(notes=notes,cc=sum(cc.values()),gap_count=gaps,
                     cc_by_controller={str(k):cc[k] for k in sorted(cc)},
                     status='partial' if problems or state.get('reader_warnings') else 'read')
    except Exception as exc:
        issue(exc)
        state['layout']='unconfirmed'
    state['issues']=dict(problems)
    return state


def diagnose(q):
    import product_edition
    from native_create import keys
    keys(q,'op source compare_to')
    p=_target(q.get('source'))
    other=_target(q['compare_to']) if 'compare_to' in q else None
    system=platform.system()
    os_kind=system if system in ('Windows','Darwin','Linux') else 'other'
    arch=platform.machine().lower()
    report=dict(schema=1,platform=os_kind,architecture=arch if arch in ('arm64','amd64','x86_64','aarch64') else 'other',
                edition='full' if product_edition.current.has_stems else 'lite',live_host=False,
                scope='aggregate_counts_only',host_playback_verified=False)
    a=report['source_stats']=_summarize(p)
    if other is not None:
        b=report['comparison_stats']=_summarize(other)
        if a['status']=='unavailable' or b['status']=='unavailable':
            report['comparison']='unknown'
        else:
            ca,cb=a['cc_by_controller'],b['cc_by_controller']
            delta={k:cb.get(k,0)-ca.get(k,0) for k in sorted(ca.keys()|cb.keys(),key=int)
                   if cb.get(k,0)!=ca.get(k,0)}
            report['observed_delta']=dict(notes=b['notes']-a['notes'],cc=b['cc']-a['cc'],cc_by_controller=delta)
            if a['status']!='read' or b['status']!='read':
                report['comparison']='incomplete'
            else:
                report['comparison']='counts_differ' if delta or a['notes']!=b['notes'] else 'counts_match_only'
    return report

