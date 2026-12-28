"""Saved-project tools. No host launch, background transport or original-file writes."""
from pathlib import Path

from native_session_read import FORMATS as READ_ONLY
from portable_projects import FORMATS as EXCHANGE

FORMATS = dict(EXCHANGE, **READ_ONLY, **{'.logicx':'Logic Pro (experimental package)', '.cpr':'Cubase','.npr':'Nuendo','.mid':'MIDI','.midi':'MIDI'})
PATH = dict(type='string', minLength=1, maxLength=4096)
TEXT = dict(type='string', minLength=1, maxLength=512)
SCALAR = dict(type=['number','string','boolean'])
CHANGE = dict(type='object',properties=dict(id=TEXT,parameter=TEXT,expect=SCALAR,value=SCALAR),
              required=['id','parameter','expect','value'],additionalProperties=False)


def tool(name,desc,props,required,edit=False):
    return dict(name=name,description=desc,
                inputSchema=dict(type='object',properties=props,required=required,additionalProperties=False),
                annotations=dict(readOnlyHint=not edit,destructiveHint=False,openWorldHint=False))


TOOLS = {t['name']:t for t in [
    tool('project_formats','List supported local file formats separately from live DAW control.',{},[]),
    tool('project_summary','Read a saved project or .logicx package using an absolute local path, returning SHA256 and counts. '
         'Does not include unsaved changes.',dict(source=PATH),['source']),
    tool('project_analyze_tempo','Offline only. Provide a backing WAV (source) for pulse/section candidates OR '
         'reviewed {beat, seconds} anchors starting at 0,0 to obtain a step tempo map. Review downbeats before writing.',
         dict(source=PATH, bpm_hint=dict(type='number'), project_start_seconds=dict(type='number'),
              anchors=dict(type='array',minItems=2,items=dict(type='object',properties=dict(
                  beat=dict(type='number'),seconds=dict(type='number')),required=['beat','seconds'],additionalProperties=False))), []),
    tool('project_set_tempo_map','Write a NEW saved CPR/NPR. Supply reviewed anchors or step tempos. '
         'Keep recorded audio at its original seconds by default. Use source_sha256 from project_summary. Check audio_timing, then verify the musical grid separately.',
         dict(source=PATH,destination=PATH,source_sha256=dict(type='string',pattern='^[a-fA-F0-9]{64}$'),
              preserve_audio_absolute_seconds=dict(type='boolean', default=True),
              tempos=dict(type='array',minItems=1,items=dict(type='object',properties=dict(tick=dict(type='number'),bpm=dict(type='number')),required=['tick','bpm'])),
              anchors=dict(type='array',minItems=2,items=dict(type='object',properties=dict(beat=dict(type='number'),seconds=dict(type='number')),required=['beat','seconds'])),
              meters=dict(type='array',minItems=1,items=dict(type='object',properties=dict(tick=dict(type='integer'),numerator=dict(type='integer'),denominator=dict(type='integer')),required=['tick','numerator','denominator']))),
         ['source','destination','source_sha256'],True),
    tool('project_query','Read IDs, values and writable fields. CPR/NPR audio events: kind=audio, 480 PPQ. Follow next_offset. FLP kinds: note, channel, playlist_item, tempo. Use selected_arrangement and file PPQ. Logic kinds: track, region, note, tempo, audio_region. 960 PPQ.',
         dict(source=PATH,track=TEXT,id=TEXT,kind=TEXT,parameter=TEXT,limit=dict(type='integer',minimum=1,maximum=100),
              offset=dict(type='integer',minimum=0,maximum=1000000000)),['source']),
    tool('project_apply_copy','Edit writable fields in a NEW same-format project. For Logic use a new .logicx directory. Supply source_sha256 '
         'and previous values from project_query. No editing the running DAW or replacing an existing file.',
         dict(source=PATH,destination=PATH,source_sha256=dict(type='string',pattern='^[a-fA-F0-9]{64}$'),
              changes=dict(type='array',items=CHANGE,minItems=1,maxItems=2048)),
         ['source','destination','source_sha256','changes'],True)]}


TICK = dict(type='integer',minimum=0,maximum=0x3fff0000)
NOTE = dict(pitch=dict(type='integer',minimum=0,maximum=127),
            velocity=dict(type='integer',minimum=1,maximum=127),
            start_tick=TICK, duration_ticks=dict(TICK,minimum=1))
LOGIC_HASH = dict(type='string',pattern='^[a-f0-9]{64}$')
LOGIC_SOURCE = dict(source=PATH,source_sha256=LOGIC_HASH,destination=PATH)


def array_of(fields,limit,minimum=1):
    return dict(type='array',minItems=minimum,maxItems=limit,
                items=dict(type='object',properties=fields,required=list(fields),additionalProperties=False))


CREATE_OPS = {'fl_create':'fl.create','logic_create':'logic.create','logic_import':'logic.import','logic_edit_notes':'logic.notes'}
TOOLS.update({t['name']:t for t in [
    tool('fl_create','Build a NEW native FL Studio .flp and companion WAV from notes. Experimental FL 20.8.4, fixed 4/4, 960 PPQ. '
         'Use absolute ticks, BPM up to 3 decimals. Keep WAV alongside project. Check in FL. For WAV tracks use transfer_project.',
         dict(destination=PATH,bpm=dict(type='number',minimum=20,maximum=360,default=120),
              tracks=array_of(dict(name=dict(type='string',minLength=1,maxLength=100),notes=array_of(NOTE,250000)),500)),
         ['destination','tracks'],True),
    tool('logic_create','Create a NEW experimental Logic Pro .logicx project from MIDI. 4/4, 960 PPQ. '
         'Use integer ticks from project start, velocity 1..127. No DAW or plugin loading. Verify in Logic.',
         dict(destination=PATH,bpm=dict(type='number',minimum=20,maximum=300,default=120),
              tracks=array_of(dict(name=dict(type='string',minLength=1,maxLength=100),notes=array_of(NOTE,10000)),32)),
         ['destination','tracks'],True),
    tool('logic_import','Convert a local .dawproject with 4/4 arrangement, MIDI and supported embedded WAV '
         'into a NEW experimental .logicx folder. Use hash from project_summary and check warnings.',
         LOGIC_SOURCE,list(LOGIC_SOURCE),True),
    tool('logic_edit_notes','Insert or delete notes in editable MIDI regions of an existing Logic package. '
         'Read project_query first. insert uses absolute 960 PPQ start_tick and region_id. delete lists note IDs. '
         'Writes a NEW .logicx copy. Requery after editing. For pitch, timing and velocity use project_apply_copy.',
         dict(**LOGIC_SOURCE,insert=array_of(dict(region_id=TEXT,**NOTE),2048,0),
              delete=dict(type='array',items=TEXT,maxItems=2048)),list(LOGIC_SOURCE),True)
]})


from migration_in import INPUTS, OUTPUTS, outputs
TOOLS['ptx_inspect']=tool('ptx_inspect','Read a saved local Pro Tools 12 .ptx with no host. Check clip positions in samples, channel grouping, file names, plugin catalog, skipped media and source SHA. Page via next_offset. Read supported fades, gain, volume, pan and markers. No PTX write, MIDI or live control.',
    dict(source=PATH,offset=dict(type='integer',minimum=0),limit=dict(type='integer',minimum=1,maximum=500)),['source'])
TOOLS['transfer_formats']=tool('transfer_formats','Saved-file cross-format routes, independent of live DAW access.',{},[])
TOOLS['transfer_project']=tool('transfer_project','Convert saved tracks into a NEW output folder. Call transfer_formats first. MIDI/LMMS are notes only. Use aaf with ACE or WAV for Pro Tools 12.5. Project.aaf prints audio levels/fades, Editable.aaf tests metadata. Pan odd tracks left and even right. For Pro Tools 12 .ptx input call ptx_inspect first. ACE keeps editable fades, clip gain, fader, supported static pan and markers. Volume changes are printed. Other PTX targets print supported edits into audio. Read PTX-编辑信息.json for exact source points. Check any uncertain clip flags before delivery. If result.partial is true, report result.ptx.skipped. For direct audio export use format ptx on supported sources. Deliver Project.ptx WITH Audio Files. Experimental 2024.10.2 structure. Host opening including 12.5 is unverified. Generic transfer omits effects, device state and automation. Recheck in the target DAW.',
           dict(source=PATH,source_sha256=dict(type='string',pattern='^[0-9a-f]{64}$'),output_dir=PATH,
                format=dict(type='string',enum=list(OUTPUTS)),
                bake_fades=dict(type='boolean',default=False,description='ACEP to dawproject only. Render fades into separate WAV clips if the DAW ignores clip fades. Replaces editable handles. See result.dawproject_fades.')),['source','source_sha256','output_dir','format'],True)
TOOLS['transfer_inspect']=tool('transfer_inspect','Read track and note counts, available target formats and source SHA before conversion.',dict(source=PATH),['source'])

def local_path(raw):
    if not isinstance(raw,str) or not 0<len(raw)<=4096:
        raise ValueError('Expected a local path')
    p=Path(raw)
    if not p.is_absolute() or raw.replace(chr(92),'/').startswith('//') or ':' in raw[len(p.anchor):]:
        raise ValueError('Only absolute local project paths are accepted')
    if p.suffix.lower() not in FORMATS or p.is_symlink():
        raise ValueError('Unsupported extension or symbolic link. See project_formats.')
    return p


def execute(name,args):
    import project_api
    import re
    schema=TOOLS[name]['inputSchema']
    if set(args)-schema['properties'].keys() or set(schema['required'])-args.keys():
        raise ValueError('Missing or unexpected argument')
    if name=='project_analyze_tempo':
        if 'source' in args:
            wav=Path(args['source'])
            if not wav.is_absolute() or wav.is_symlink() or str(wav).startswith(('//',chr(92)*2)):
                raise ValueError('Use a local WAV path')
        return project_api.execute(dict(op='analyze_tempo',**args))
    if name=='project_set_tempo_map':
        src,dest=local_path(args['source']),local_path(args['destination'])
        if src.suffix.lower() not in ('.cpr','.npr') or src.suffix.lower()!=dest.suffix.lower() or dest.exists():
            raise ValueError('Choose a new CPR or NPR next to the saved project')
        request=dict(args)
        request.setdefault('preserve_audio_absolute_seconds', True)
        return dict(project_api.execute(dict(op='set_tempo_map',**request)),scope='saved_file_copy')
    if name=='ptx_inspect':
        return project_api.execute(dict(op='ptx.inspect',**args))
    if name=='transfer_formats':
        return dict(routes={x:outputs(x) for x in INPUTS},scope='saved_files',trial=True,notes_only=['mid','mmp','mmpz'],
                    dawproject='ACEP clip fades are metadata by default. Use bake_fades=true on transfer_project to render them into the embedded WAVs when the destination ignores fade handles.',
                    ptx='PTX 12 to ACE keeps supported fades, levels and markers. Other targets print fades and levels. Call ptx_inspect. Use format ptx for experimental new sessions with rendered audio clips. Keep Audio Files. No in-place edit. Check result.partial and result.ptx.skipped.',
                    aaf='Audio interchange. Open Project.aaf in a new session. PTX is also supported as a read-only source.',limits='WAV only in general XML output. No empty outputs. Check media, fixed tempo, instruments, routing and DAW compatibility.')
    if name in ('transfer_inspect','transfer_project'):
        import migration
        p=Path(args['source'])
        if not p.is_absolute() or p.as_posix().startswith('//') or p.is_symlink() or p.suffix.lower() not in INPUTS:
            raise ValueError('Choose a supported local project')
        if name=='transfer_inspect':return migration.inspect(p)
        parent=Path(args['output_dir'])
        if not parent.is_absolute() or parent.as_posix().startswith('//') or parent.is_symlink() or not parent.resolve().is_dir():
            raise ValueError('Choose a local output directory')
        if args['format'] not in outputs(p.suffix.lower()) or migration.digest(p)!=args['source_sha256']:
            raise ValueError('Unsupported target or source changed')
        bake=args.get('bake_fades',False)
        if bake and (p.suffix.lower()!='.acep' or args['format']!='dawproject'):
            raise ValueError('bake_fades is only available for ACEP to DAWproject via this tool')
        return project_api.transfer_project(dict(op='transfer',source=str(p),format=args['format'],output_dir=str(parent),bake_fades=bake))
    if name in CREATE_OPS:
        data=project_api.execute(dict(op=CREATE_OPS[name],**args))
        return dict(data,scope='saved_file_copy' if name=='logic_edit_notes' else 'new_saved_project')
    if name=='project_formats':
        return dict(scope='saved_files',formats=[
            dict(suffix=ext,format=display,access='read_only' if ext in READ_ONLY else 'mapped_copy')
            for ext,display in FORMATS.items()]+[dict(suffix='.ptx',format='Pro Tools 12',access='read_only')],
            pro_tools='ptx_inspect for native audio timeline; transfer_project writes other formats. Use transfer_project format ptx for experimental new audio sessions. Include Audio Files. No in-place edit.',
            fl_studio='fl_create for new FLP, transfer_project format flp for migration. FL 20.8.4 trial, keep WAV files.',
            exchange='Use .dawproject for DAWproject exports. No native access is implied by exchange support.')
    if Path(args['source']).suffix.lower()=='.ptx':
        if name!='project_summary':raise ValueError('PTX is read-only. Use ptx_inspect or transfer_project.')
        data=project_api.execute(dict(op='ptx.inspect',source=args['source'],limit=1))
        data.pop('clips')
        data.pop('next_offset')
        data.pop('offset')
        return data
    src=local_path(args['source'])
    if not (src.is_dir() if src.suffix.lower()=='.logicx' else src.is_file()):
        raise ValueError('Source file does not exist')
    op={'project_summary':'summary','project_query':'query','project_apply_copy':'apply'}[name]
    if op=='apply':
        dest=local_path(args['destination'])
        if src.suffix.lower() in READ_ONLY or dest.suffix.lower()!=src.suffix.lower() or dest.exists():
            raise ValueError('Read-only format or invalid destination. Use a new same-format file.')
        if not re.fullmatch('[0-9a-f]{64}',args['source_sha256']):
            raise ValueError('Re-read the source fingerprint')
        rows=args['changes']
        if type(rows)!=list or not 1<=len(rows)<=2048:
            raise ValueError('Expected 1 to 2048 changes')
        for row in rows:
            if (not isinstance(row,dict) or set(row)!=set(CHANGE['required']) or
                any(not isinstance(row[k],str) or not 0<len(row[k])<=512 for k in ('id','parameter')) or
                any(type(row[k]) not in (int,float,str,bool) for k in ('expect','value'))):
                raise ValueError('Invalid change')
    data=project_api.execute(dict(op=op,**args))
    return dict(data,scope='saved_file_copy' if op=='apply' else 'saved_file')
