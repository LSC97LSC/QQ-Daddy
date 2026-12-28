"""Build the portable SONG helper from the same production readers, guards and writer."""
from pathlib import Path
import ast
import io
import zipfile

HERE=Path(__file__).resolve().parent
APP=HERE.parent/'App'
PROGRAM='QQ Daddy SONG.pyz'
GUIDE='15-Studio One 原生工程.md'


def subset(file, names):
    src=(APP/file).read_text('utf8')
    functions={n.name:n for n in ast.parse(src).body if isinstance(n,(ast.FunctionDef,ast.ClassDef))}
    return '\n\n'.join(ast.get_source_segment(src,functions[n]) for n in names)+'\n'


def build(version):
    # No native binaries, external wheels, plug-in loaders or network access.
    bundle=io.BytesIO()
    with zipfile.ZipFile(bundle,'w') as z:
        def add(name,src):
            compile(src,name,'exec')
            z.writestr(zipfile.ZipInfo(name),src.encode('utf8'),compress_type=zipfile.ZIP_DEFLATED)
        for name in ('native_session_read.py','studio_performance.py','studio_write.py','studio_transfer.py','studio_xml.py',
                     'parameter_model.py','parameter_midi.py'):
            add(name,(APP/name).read_text('utf8'))
        add('portable_projects.py','import hashlib\n'+subset('portable_projects.py',['digest']))
        add('rpp_transfer.py','from studio_write import require as need\n'+subset('rpp_transfer.py',['bend']))
        add('project_api.py','from parameter_model import number\n'+subset('project_api.py',['matches','records','page']))
        add('migration.py','VERSION='+repr(version)+'\n'+subset('migration.py',['counts']))
        session=ast.parse(subset('migration_in.py',['Session'])).body[0]
        keep={'__init__','warn','track','control','note','timing','read','midi'}
        session.body=[fn for fn in session.body if getattr(fn,'name',None) in keep]
        assert {fn.name for fn in session.body}==keep
        add('migration_in.py',"""from bisect import bisect_right
import math,re
from studio_write import require as need
INPUTS={'.mid','.midi'}
OUTPUTS=('song',)
PTX_AUDIO_INPUTS=set()
"""+subset('migration_in.py',['fmt','outputs','label','num','clock'])+ast.unparse(session)+'\n')
        add('__main__.py',(HERE/'song_portable.py').read_text('utf8'))
    return bundle.getvalue()


def entries(index):
    index['studio_one']=dict(guide=GUIDE,program=PROGRAM,requires='Python 3.10+ for portable only',
        cli=['summary','query','gaps','apply','song.replace_notes','transfer'],
        mcp_saved=['project_summary','project_query','project_apply_copy','transfer_inspect','transfer_project'],
        live='experimental MCU: host_status, studio_transport, studio_channel',template='Host-saved .song with independent MusicParts and one local WAV placeholder per audio track, matched in track order',
        routes=['.mid','.midi','.cpr','.npr','.acep','.dawproject','.wav','.rpp'],scope='Installed CLI: MIDI notes and simple WAV into SONG. Existing SONG: use writable on note, track, tempo and audio.',
        fields=dict(track=['muted'],tempo=['bpm'],audio=['start_beats','length_beats','fade_in_seconds','fade_out_seconds']),
        reverse='Installed CLI: SONG to CPR/NPR/RPP/DAWproject can include simple WAV events under the source folder. Check song_audio and partial.',
        timing='content_start and length in clip-local beats. Velocity greater than 0 through 1.',
        portable='Native .song editing and MIDI input standalone. CPR/NPR requires --cli and temporary MIDI.',
        host_open_verified=False)
    return {PROGRAM:build(index['version']),GUIDE:(HERE.parent/'Manuals'/GUIDE).read_bytes(),
            'song_recheck.py':(HERE/'song_recheck.py').read_bytes()}


def field_kit(agent_zip, destination):
    """Derive a minimal recheck kit from the verified edition ZIP."""
    readme=(HERE.parent/'Manuals'/'Studio One 原生工程联测 - 给 Agent.md').read_bytes()
    with zipfile.ZipFile(agent_zip) as product:
        fields={'00-先读我.md':readme,
                **{name:product.read(name) for name in (GUIDE,PROGRAM,'song_recheck.py','17-工程迁徙与实时控制.md','daw_recheck.py')}}
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w') as z:
        for name,data in fields.items():
            z.writestr(zipfile.ZipInfo(name),data,compress_type=zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(io.BytesIO(out.getvalue())) as check:
        if check.testzip() or check.namelist()!=list(fields):
            raise ValueError('SONG field kit integrity failure')
    with Path(destination).open('xb') as file:
        file.write(out.getvalue())
