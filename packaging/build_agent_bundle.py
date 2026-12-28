"""Build each edition's Agent ZIP from its CLI, guide and bundled three-note fixture."""
import argparse
from hashlib import sha256
import io
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import wave
import zipfile

from edition_docs import AGENT_BUNDLE_FILENAME, AGENT_GUIDE_FILENAME, agent_guide

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "App"))
from product_edition import FULL, LITE

INDEX = "Agent接口索引.json"
SAMPLE = "试听示例.wav"


def fixture():
    data = io.BytesIO()
    with wave.open(data, "wb") as out:
        out.setparams((2, 2, 48000, 0, "NONE", ""))
        buf = bytearray()
        for i in range(48000):
            n = round(4096 * math.sin(math.tau * 440 * i / 48000))
            buf.extend(struct.pack("<hh", n, n))
        out.writeframes(buf)
    return data.getvalue()


def invoke(cli, option, payload, *extra):
    reply = subprocess.run([str(cli), option, *extra], input=payload, capture_output=True,
                           check=True, timeout=30)
    return reply.stdout


def catalog(cli, edition):
    requests = [
        dict(id=1, method="initialize", params=dict(protocolVersion="2025-06-18",
             capabilities={}, clientInfo=dict(name="QQ-Daddy-guide", version=edition.version))),
        dict(method="notifications/initialized"),
        dict(id=2, method="tools/list"),
        dict(id=3, method="tools/call", params=dict(name="list_hosts", arguments={})),
        dict(id=4, method="tools/call", params=dict(name="project_formats", arguments={})),
    ]
    data = b"".join((json.dumps(dict(req, jsonrpc="2.0")) + "\n").encode() for req in requests)
    answers = [json.loads(line) for line in invoke(cli, "--daw-mcp", data).splitlines()]
    if [row["id"] for row in answers] != [1, 2, 3, 4]:
        raise ValueError("Incomplete MCP handshake")
    hello, listing, hosts, formats = [row["result"] for row in answers]
    tools = listing["tools"]
    instrument = json.loads(invoke(cli, "--project-api", b'{"op":"instrument.help"}', "-"))
    if hello["serverInfo"]["version"] != edition.version or instrument["version"] != edition.version:
        raise ValueError("The CLI, product and guide versions must match")
    names = {item["name"] for item in tools}
    if len(names) != len(tools) or not {"render_sources", "listen_render", "release_render"} <= names:
        raise ValueError("Unexpected MCP tool catalog")
    return dict(product=edition.name, version=edition.version,
                purpose="按任务选择调用入口。运行时请以目标电脑实际 tools/list 和宿主回执为准。",
                guide=AGENT_GUIDE_FILENAME,
                cli=dict(program=cli.name, args=["--project-api", "-"],
                         input="一个 UTF-8 JSON 对象，含 op。完整用法见指南。",
                         read_example={"op": "query", "source": "Melody.cpr", "kind": "note"},
                         instrument_help=instrument, edition_has_stems=edition.has_stems),
                mcp=dict(program=cli.name, args=["--daw-mcp"], transport="stdio",
                         scope="本版接口清单，工具存在不代表宿主已经联机。只在用户要求联机时连接实际工程。",
                         hosts=hosts["structuredContent"]["hosts"], formats=formats["structuredContent"]["formats"],
                         tool_count=len(tools), tools=tools),
                examples=dict(source_file=SAMPLE, frames=48000, expected_peak_dbfs=-18.06,
                              expected_rms_dbfs=-21.07, note_file="Melody.cpr", expected_pitches=[60, 64, 67]))


LOGIC_APP = 'QQ Daddy Logic.pyz'
LOGIC_CREATE = '新建Logic工程.json'
LOGIC_LICENSE = 'Logic-THIRD-PARTY.txt'


def logic_app(index):
    # Same implementation and schemas as the full CLI, with a stdlib-only stdio entry.
    app = HERE.parent / 'App'
    data = io.BytesIO()
    names = {'project_formats','project_summary','project_query','project_apply_copy',
             'logic_import','logic_create','logic_edit_notes'}
    tools = [x.copy() for x in index['mcp']['tools'] if x['name'] in names]
    if len(tools)!=len(names):raise ValueError('Missing Logic tools')
    for tool in tools:
        if tool['name']=='project_summary':
            tool['description']='Read a saved native .logicx summary or fingerprint a .dawproject for import.'
        elif tool['name']=='project_query':
            tool['description']='Read saved .logicx tracks, regions, notes, tempo or audio_region in 960 PPQ.'
    index['logic_portable'] = dict(program=LOGIC_APP,requires="Python 3.10+",args=['--daw-mcp'],
                                   tools=sorted(names),scope="Logic offline only, DAWproject hash and import")
    with zipfile.ZipFile(data,'w') as archive:
        def add(name,b):
            item = zipfile.ZipInfo(name)
            item.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(item,b)
        add('__main__.py',(HERE/'logic_portable.py').read_bytes())
        add('tools.json',json.dumps(dict(version=index['version'],tools=tools)).encode())
        for file in ['logic_project.py','logic_import.py',LOGIC_LICENSE]:
            add(file,(app/file).read_bytes())
        for pkg,folder in [('logicx','data'),('daw2logic','fixtures')]:
            paths = list((app/pkg).glob('*.py'))+list((app/pkg/folder).rglob('*'))
            for p in sorted(paths):
                if p.is_file():add(p.relative_to(app).as_posix(),p.read_bytes())
    return data.getvalue()


def logic_example():
    return json.dumps(dict(op="logic.create",destination="<请填写一个不存在的 .logicx 绝对路径>",bpm=100,
                      tracks=[dict(name="Piano",notes=[dict(pitch=p,velocity=90,start_tick=i*960,duration_ticks=720)
                              for i,p in enumerate([60,64,67])])]),ensure_ascii=False,indent=2).encode('utf8')


def build(cli, lite):
    edition = LITE if lite else FULL
    kit = HERE / "agent-kits" / ("lite" if lite else "full") / AGENT_BUNDLE_FILENAME
    index = catalog(cli, edition)
    guide = agent_guide(lite, edition.name, edition.version)
    if INDEX not in guide or SAMPLE not in guide or ("stems.split" in guide) != edition.has_stems:
        raise ValueError("Missing example or incorrect edition")
    with zipfile.ZipFile(kit) as archive:
        if archive.testzip():
            raise ValueError("Invalid sample archive")
        keep = {name: archive.read(name) for name in archive.namelist()
                if name not in (INDEX, SAMPLE, AGENT_GUIDE_FILENAME, LOGIC_APP, LOGIC_CREATE, LOGIC_LICENSE)}
    if not {"Melody.cpr", "读取音符.json", "request.json"} <= keep.keys():
        raise ValueError("Missing CPR fixture")
    portable = logic_app(index)
    index['create_from_scratch'] = dict(start='00-先读我.md', script='create_and_verify.py', score='score.json',
        command='python create_and_verify.py score.json Demo.cpr', outputs=['.cpr', '.npr', '.logicx', '.flp'],
        requires=dict(flp='QQ Daddy CLI', cpr='QQ Daddy CLI', npr='QQ Daddy CLI', logicx='bundled QQ Daddy Logic.pyz'),
        example=dict(bpm=100, tracks_with_notes=2, notes=5, verified=True))
    index['instrument_workflow'] = dict(script='audition_instrument.py',
        offline='instrument_discover instrument_probe instrument_presets instrument_load saved_instrument_parameters set_saved_instrument_parameters instrument_audition compare_renders listen_render release_render'.split(),
        live='live_instrument_discover instrument_parameters set_instrument_parameter load_live_instrument_program'.split(),
        scopes='Offline ParamID and live tag/index are distinct. Live programs require a verifiable public selector.')
    index['transfer'] = dict(steps=['transfer_formats','transfer_inspect','transfer_project'],verify='Read warnings and check the file in its destination DAW.')
    live = '01-Ableton Live 首次连接.md'
    index['ableton_first_run'] = dict(guide=live, read_only_check='live_check.py',
        qq_daddy=dict(script='AbletonMCP',port=9877,verify=['host_status','list_channels']),
        producer_pal=dict(separate=True,url='http://localhost:3350/mcp',
            verify=['tools/list','ppal-connect','ppal-read-live-set'],install='https://producer-pal.org/installation/codex-cli'))
    extras = {live: (HERE.parent/'Manuals'/live).read_bytes(),
              'live_check.py': (HERE/'live_check.py').read_bytes(),
              'audition_instrument.py': (HERE/'audition_instrument.py').read_bytes(),
              '00-先读我.md': ('# ' + edition.name + ' ' + edition.version + ' · 开始使用\n\n' +
              '这份 ZIP 帮助 Agent 使用 QQ Daddy 操作工程。先根据用户目标选择离线文件、实时连接或创建工程。\n\n' +
              '## 要操作正在运行的 Ableton Live？\n\n先读 [01-Ableton Live 首次连接.md](01-Ableton%20Live%20首次连接.md)。'
              '请主动告诉音乐人需要自行安装和启用的组件。用 QQ Daddy 查看轨道或调音量要先启用 AbletonMCP（9877）。'
              '在 Live 里加载 VST3、写入 MIDI 可另装 Producer Pal（3350），需要 Max for Live。两条连接分别查验。'
              '可运行 live_check.py 做只读检查。离线读取 .als 不需要安装这两项。\n\n## 从零创建工程\n\n' +
              guide.split('### 从零创建工程，先看这里\n\n')[1].split('### 先选任务')[0] +
              '\n其他任务及完整接口说明请读《' + AGENT_GUIDE_FILENAME + '》。\n').encode('utf8'),
              'create_and_verify.py': (HERE/'create_and_verify.py').read_bytes(),
              'score.json': (HERE/'score.json').read_bytes()}
    import tempfile
    score=json.loads(extras['score.json'])
    request=dict(op='fl.create',bpm=score['bpm'],tracks=[
        dict(name=t['name'],notes=[dict(pitch=n['pitch'],velocity=n['velocity'],start_tick=round(960*n['beat']),
            duration_ticks=round(960*n['length'])) for n in t['notes']]) for t in score['tracks']])
    index['fl_studio']=dict(mcp='fl_create',cli='fl.create',ppq=960,seconds='create_project',
                            transfer='flp',example='FL Studio/Melody.flp',keep_wav=True,host_open_verified=False)
    with tempfile.TemporaryDirectory(prefix='qd-fl-') as folder:
        path=Path(folder)/'Melody.flp'
        result=json.loads(invoke(cli,'--project-api',json.dumps(dict(request,destination=str(path))).encode(),'-'))['result']
        if result['notes']!=5 or result['source_sha256']!=sha256(path.read_bytes()).hexdigest():
            raise ValueError('FLP verification failed')
        for name in [path.name,*result['media']]:
            extras['FL Studio/'+name]=path.with_name(name).read_bytes()
    extras['新建FL工程.json']=json.dumps(dict(request,destination='D:/Music/New.flp'),ensure_ascii=False,indent=2).encode()
    for name in list(keep):
        if name.startswith('FL Studio/'):keep.pop(name)
    for name in extras:
        keep.pop(name, None)
    entries = {**extras, AGENT_GUIDE_FILENAME: guide.encode("utf8"),
               INDEX: json.dumps(index, ensure_ascii=False, indent=2).encode("utf8"),
               **keep, SAMPLE: fixture(), LOGIC_APP: portable, LOGIC_CREATE: logic_example(),
               LOGIC_LICENSE: (HERE.parent/'App'/LOGIC_LICENSE).read_bytes()}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name, raw in entries.items():
            item = zipfile.ZipInfo(name)
            item.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(item, raw)
    raw = buf.getvalue()
    return kit, raw


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edition", choices=["full", "lite"])
    parser.add_argument("cli", type=Path, help="Corresponding built QQ Daddy CLI.exe")
    args = parser.parse_args()
    kit, raw = build(args.cli.resolve(strict=True), args.edition == "lite")
    if kit.read_bytes() != raw:
        kit.write_bytes(raw)
    print(kit, sha256(raw).hexdigest())
