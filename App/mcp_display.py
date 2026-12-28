"""On-demand display routing. No discovery, authorization change, or capture on import."""
import math
import re
import time

from mcp_projects import tool

# Only these known "no chart" states can use an explicitly supplied, independent
# offline request. Ambiguity (including legacy unavailable) fails closed.
EMPTY = frozenset(('hidden','display_hidden','no_display','no_history','no_graph_history',
                   'no_data','provider_missing','unsupported_role','no_retained_history'))
DENIED = frozenset(('denied','permission_denied','access_disabled',
                    'disabled','unauthorized','not_authorized','revoked','not_shared','access_denied'))
STALE = frozenset(('stale_binding_refresh_rack','instance_changed','capture_changed',
                   'stale_binding','history_changed','expired','instance_missing','not_found'))
DELAY = frozenset(('pending','busy','still_collecting'))


def status_id(value, default=None):
    return value if isinstance(value,str) and re.fullmatch('[a-z][a-z0-9_]{1,59}',value) else default


def availability(status, reason=None, *, discovered=None, authorized=None, readable=None, history=None):
    """None means unconfirmed. The reason is an optional provider detail, never a guess."""
    reason=status_id(reason)
    status=status_id(status,'unavailable')
    code=reason if reason and status in ('unavailable','request_refused','error','unknown') else status
    if reason=='stale':
        code=reason
    if status in DENIED or reason in DENIED:
        if reason in DENIED:
            code=reason
        authorized=readable=False
        history=None
        hint='Access is off or refused. Stop. Do not change sharing.'
    elif status in STALE or reason in STALE:
        if reason in STALE:
            code=reason
        discovered=authorized=readable=history=None
        hint='Refresh the instance, slot binding or capture. Do not retry this target.'
    elif reason in ('hide_pending','held_expired'):
        readable=False
        if reason in ('hide_pending','held_expired'):
            code=reason
        hint='The retained snapshot is pending or expired. Check the current target without forcing playback.'
    elif code=='stale':
        readable=False
        hint='Snapshot changed or is too old. Check the current view, transport and target. Do not replay or treat as silence.'
    elif code=='access_disabled_or_unavailable':
        readable=False
        hint='Access could not be verified. Check the shared instance without changing permissions.'
    elif code=='available':
        discovered=True
        hint='Match the exact instance and track before reading. Listing alone cannot verify history.'
    elif code=='no_instances':
        discovered=False
        hint='No shared instance found. Check provider and sharing. No conclusion about sound.'
    elif code in ('hidden','display_hidden','no_display'):
        readable=False
        hint='Display is not exposed. A retained buffer may still exist. Never force a window or ECO change.'
    elif code in ('no_history','no_graph_history','no_data','no_retained_history'):
        readable=history=False
        hint='No usable history for this request. Do not infer silence. Capture new input only with permission.'
    elif code in ('unsupported_role','provider_missing'):
        readable=False
        hint='No compatible graph for this path. Check the plugin-specific reader and role.'
    elif code in DELAY:
        readable=False
        hint='No completed result. No continuous polling or automatic new capture.'
    elif code in ('ready','current_only','inspection'):
        hint=('Use the returned origin, clock, units and coverage. Sound is unverified.' if history else
              'Only metadata or meters confirmed. Check the capture ID or select a supported graph.')
    elif code in ('helper_missing','host_readonly_helper_missing','db_client_version_unverified'):
        hint='Check the matching installed helper. Do not launch a rack or an unverified script.'
    else:
        hint='No confirmed graph. Check the helper, exact target and access. Do not infer a cause or silence.'
    return dict(status=status,reason=reason,code=code,discovered=discovered,authorized=authorized,
                readable=readable,history_available=history,next=hint)


def _numbers(seq):
    return (isinstance(seq,list) and bool(seq) and
            all(type(v) in (int,float) and math.isfinite(v) for v in seq))


def _graph(d):
    # Do not treat peak meters, an empty array or ready-without-points as a chart.
    count=d.get('count')
    if type(count) is not int or count<1:
        return False
    if d.get('source')=='hardware_return':
        return all(isinstance(d.get(k),list) and d[k] and
                   all(_numbers(row) and len(row)==count for row in d[k])
                   for k in ('beforeLinear','afterLinear'))
    rows=d.get('curves')
    return (d.get('source')=='plugin_native' and isinstance(rows,list) and bool(rows) and
            all(isinstance(r,dict) and _numbers(r.get('values')) and len(r['values'])==count for r in rows))


def _flag(value):
    return value if type(value) is bool else None


def retained_window(state,meta):
    # A ChainScope window has its own bus and clock. Only pass through its
    # address, never select a bus or initiate a capture on the user's behalf.
    if not isinstance(meta,dict) or state['authorized'] is False or state['code'] in STALE:
        return state
    if meta.get('permission') is False:
        return availability('denied',discovered=True)
    if meta.get('permission') is True:
        state['authorized']=True
    window=meta.get('window')
    if (meta.get('permission') is True and meta.get('retained') is True
            and isinstance(window,str) and re.fullmatch('[a-zA-Z0-9_-]{1,128}',window)
            and meta.get('reasonCode') not in ('expired','denied')):
        state['retained_window']=window
        if state['history_available'] is not True:
            state['next']='A separate ChainScope window is retained. Verify its bus and range before plugin_history_window. Do not release a user-owned window.'
    return state


def assess(p,op,data,display=None):
    if display is not None:
        if display.get('authorized') is False:
            return availability('denied',discovered=True)
        status=display.get('status','unavailable')
        reason=display.get('reasonCode')
        found=_flag(display.get('providerFound'))
        history=_flag(display.get('historyAvailable'))
        if status=='ready':
            if (display.get('readable') is False or history is False or found is False
                    or status_id(reason) in STALE or not _graph(display)):
                return availability('invalid_graph',reason,discovered=True)
            state=availability('ready',reason,discovered=True,authorized=True,readable=True,history=True)
            state['retained']=(display.get('historyState')=='retained' or
                               display.get('mode') in ('frozen','transport_held'))
        else:
            if status=='no_graph_history' and reason in ('hidden','no_history'):
                state=availability('unavailable',reason,discovered=True)
                state['status']=status
            else:
                state=availability(status,reason,discovered=True,authorized=_flag(display.get('authorized')),
                                   readable=False if display.get('readable') is False else None)
            if history is False:
                state['history_available']=False
        state['provider_found']=found
        return state
    if p in ('bridge','live'):
        return availability('inspection',discovered=True,readable=True) # rack metadata only
    found=False
    if p=='chainscope':
        for row in data.get('curves') or []:
            wave=row.get('waveform') or {}
            spectrum=row.get('spectrum') or {}
            if any(_numbers(x) for channel in (wave,spectrum) for x in channel.values()):
                found=True
                break
    elif p=='super':
        current=data.get('current') or {}
        found=any(ch.get('rows') for ch in current.get('channels') or [])
        if op=='qqsc_loudness':
            found=any((current.get(k) or {}).get('measuredSeconds',0)>0
                      for k in ('inputLoudness','outputLoudness'))
    elif p=='db5035':
        found=data.get('rows') and op in ('history','read')
    if found:
        state=availability('ready',discovered=True,authorized=True,readable=True,history=True)
        if p=='super':
            state['retained']=_flag(current.get('heldAtHide'))
            if state['retained']:
                state['next']='Last complete chart held at hide. Do not treat as current playback or live metering.'
    else:
        state=availability('inspection' if op=='inspect' else 'current_only',discovered=True,readable=True)
    return retained_window(state,data.get('display_v1')) if p=='chainscope' else state


def schema(history):
    import mcp_render
    return tool('plugin_display',
        'Windows/macOS. history: exact native target only, never replays. effect: independent offline preview only, '
        'no live access. prefer_history: supply both targets only if a separate offline replay is authorized. '
        'No guessing, no auto-capture. Use native as plugin_history_read (graph, DB capture required) or '
        'plugin_history_rack (full slot binding). Use preview as render_display after render_sources and '
        'render_chain with explicit chain. Match the two targets yourself. Only a known missing chart permits '
        'replay. Never substitutes for live evidence. After preview, listen_render and release_render.',
        dict(intent=dict(type='string',enum=['history','effect','prefer_history']),
             native=dict(type='object',oneOf=[history['plugin_history_'+x]['inputSchema'] for x in ('read','rack')]),
             preview=mcp_render.TOOLS['render_display']['inputSchema']),['intent'],True)


def execute(a):
    import mcp_history as h
    import mcp_render
    intent=a.get('intent')
    if intent not in ('history','effect','prefer_history'):
        raise ValueError('Choose history, effect or prefer_history.')
    keys=['intent']
    if intent!='effect':
        keys.append('native')
    if intent!='history':
        keys.append('preview')
    h._fields(a,keys)
    if 'preview' in a:
        # Validate shape before touching any shared helper. File checks stay in render_display.
        preview=a['preview']
        mcp_render.validate(preview,mcp_render.TOOLS['render_display']['inputSchema'])
        if 'chain' not in preview:
            raise ValueError('Specify the independent preview chain explicitly. Repeat render_chain.')
    status=None
    if 'native' in a:
        target=a['native']
        if type(target) is not dict:
            raise ValueError('Expected a native target.')
        p=target.get('provider')
        if p not in h.PROVIDERS or 'instance' not in target:
            raise ValueError('Confirm the exact provider and full instance.')
        rack=p in ('bridge','live')
        if (rack and 'slot' not in target or p=='chainscope' and target.get('section','display')!='display'
                or p=='db5035' and 'capture' not in target):
            raise ValueError('Need a graph target. For a rack use a complete slot. For DB use a retained capture.')
        name='plugin_history_rack' if rack else 'plugin_history_read'
        try:
            before=time.monotonic()
            answer=h.invoke(name,target)
            # Live can complete a pending read asynchronously. Use the same
            # full binding once inside its cache window; do not retry a write.
            if (p=='live' and answer['availability']['code']=='pending' and
                    answer['availability']['reason'] in (None,'pending') and time.monotonic()-before<1.25):
                time.sleep(.06)
                answer=h.invoke(name,target)
            status=answer['availability']
            if (status['history_available'] is True or intent=='history' or not _can_preview(status)):
                return dict(answer,route='native',intent=intent),[]
        except h.Unavailable as exc:
            status=exc.availability
            if intent=='history' or not _can_preview(status):
                raise
    try:
        result,images=mcp_render.execute('render_display',preview)
    except ValueError as exc:
        if status is None:
            raise
        raise ValueError('Native '+status['code']+'; separate preview failed: '+str(exc)) from None
    result.update(intent=intent,route='isolated_preview',live_host=False,verified_sound=False,
                  native_availability=status,history_substitute=False,
                  next='Independent reproduction only. Check display status and validity. Listen then release_render(handle).')
    return result,images


def _can_preview(state):
    code=state['code']
    detail={'hidden':'visible_window_required','no_history':'empty_display_generation'}.get(code)
    return (code in EMPTY and state['reason'] in (None,code,detail)
            and state['authorized'] is not False and state['readable'] is False
            and 'retained_window' not in state)
