"""Write the three reader-facing documents next to a Windows edition's deliverables."""
import argparse
import base64
from html import escape
from pathlib import Path
import re

MANUALS = Path(__file__).resolve().parents[1] / 'Manuals'
TEMPLATES = MANUALS / 'editions'
AGENT_GUIDE_FILENAME = 'QQ Daddy - Agent 使用指南（请把这个喂给AI）.md'
AGENT_BUNDLE_FILENAME = '请把这个喂给agent.zip'


def optional_downloads():
    import json
    catalog = json.loads((MANUALS.parent / 'App/Models/MSST/catalog.json').read_text(encoding='utf8'))
    rows = [
        ('vocals_big','人声优先','Vocals','Big Beta 5e'), ('pure_inst','纯伴奏优先','Instrumental','Inst v2'),
        ('duality','人声与伴奏均衡','Vocals and instrumental','Duality v2'), ('song4','整曲四轨','Four stems','BS-RoFormer FT'),
        ('cinema','对白、音乐、音效','Dialogue, music, effects','BandIt+'), ('denoise','降噪','Denoise','aufr33'),
        ('denoise_strong','强降噪','Strong denoise','aufr33'), ('dry','去混响','Dereverb','anvuew'),
        ('dry_soft','温和去混响','Gentle dereverb','anvuew'), ('echo','混响与回声','Reverb and echo','Fused'),
        ('large_room','大空间混响','Large room reverb','Big Reverb'), ('crowd','现场人群','Crowd','aufr33 / viperx'),
        ('breath','呼吸分离','Breaths','Breath'), ('breath_soft','温和呼吸分离','Gentle breaths','Breath Soft'),
        ('voices','男声与女声','Male and female vocals','aufr33'), ('similarity','相似与差异','Similarity and difference','MDX23C Similarity')]
    if {r[0] for r in rows} != set(catalog):
        raise ValueError("Update the list of optional models in the guide")
    return ''.join(f'<tr><td><span data-zh>{zh}</span><span data-en>{en}</span></td><td>{model}</td><td>{catalog[key]["bytes"]/1e6:.0f} MB</td></tr>' for key,zh,en,model in rows)


def user_manual(lite, product, version):
    doc = (TEMPLATES / 'user-guide.html').read_text(encoding='utf-8')
    doc = doc.replace('{{daw_tools}}', (TEMPLATES / 'daw-tools.html').read_text(encoding='utf8'))
    doc = doc.replace('{{daw_matrix}}', (TEMPLATES / 'daw-matrix.html').read_text(encoding='utf8'))
    doc = re.sub(r'{{full}}(.*?){{/full}}', lambda m: '' if lite else m[1], doc, flags=re.S)
    if not lite:
        doc = doc.replace('{{model_rows}}', optional_downloads())
    doc = doc.replace('{{product}}', escape(product)).replace('{{version}}', escape(version))
    for key in ('home', 'transfer', 'score', 'stems'):
        if '{{' + key + '}}' not in doc:
            continue
        image = ('home-lite' if lite else 'home-full') if key == 'home' else key
        data = (TEMPLATES / 'images' / (image + '.png')).read_bytes()
        doc = doc.replace('{{' + key + '}}', 'data:image/png;base64,' + base64.b64encode(data).decode('ascii'))
    doc = doc.replace('{{agent_bundle_filename}}', escape(AGENT_BUNDLE_FILENAME))
    doc = doc.replace('{{edition_folder}}', 'Lite版' if lite else '完整版')
    if '{{' in doc:
        raise ValueError('Unresolved user-guide field')
    return doc


def install_guide(kind, product, version):
    if kind == 'portable':
        zh = [
            '完整保留这个文件夹。双击「QQ Daddy Lite.exe」打开，首页有「音频转MIDI」和「迁徙工程」两个入口。',
            '桌面试用无需运行安装器。日后移动整包时，请同时移动 _internal、Models、Reference Tools 和编辑器。选择有写入权限的位置，新谱面默认放在 Scores 子目录。',
            '先用 Examples → Prism AB → 01-Chords → Source.wav 试音频转 MIDI。想直接听识别结果，也可在编辑器中打开同目录的 Review.qqscore。',
            'Plug-ins 中的 QQ Daddy.vst3 是给支持 ARA 的宿主使用的配套插件。只试独立应用时无需复制插件。已有完整版插件的电脑可直接试用此文件夹里的独立编辑器。']
        en = [
            'Keep the folder intact. Open QQ Daddy Lite.exe and choose Audio to MIDI or Project Transfer.',
            'This preview runs directly from a writable folder. Move the whole folder together, including _internal, Models, Reference Tools and the editor. New scores default to the Scores subfolder.',
            'To try transcription, choose Examples → Prism AB → 01-Chords → Source.wav. To inspect an existing take, open Review.qqscore from the same example in the editor.',
            'Plug-ins contains the companion ARA plug-in for compatible hosts. The standalone preview requires no system plug-in changes.']
    elif kind == 'desktop-update':
        zh = [
            '本文件夹用于更新已安装的 Windows 完整版。退出 QQ Daddy 主程序和独立谱面编辑器。',
            '将本目录的三个 EXE 和 _internal 文件夹复制到原安装目录，合并同名文件夹并替换同名文件。原分轨引擎、模型和谱面沿用已有安装。',
            '打开 QQ Daddy.exe，点击「音频转MIDI」。左上角的「返回主页」可从空白页或已打开的谱面直接回到三个功能入口。']
        en = [
            'This folder updates an existing Windows Full installation. Exit the QQ Daddy desktop app and standalone score editor.',
            'Copy the three executables and the _internal folder into the installed application directory. Merge the folders and replace matching files. The update uses the existing models, engine and scores.',
            'Open QQ Daddy.exe and choose Audio to MIDI. Back to home in the upper left returns to the three modules from the empty or loaded editor.']
    elif kind == 'update':
        zh = [
            '此目录提供已安装完整版用户的 Windows ARA 1.4.56 更新。首次使用整套软件，需要完整版安装包；本次双版本预览交付的是 ARA 更新。',
            '更新前保存工程并退出占用该插件的宿主。将整个 QQ Daddy.vst3 文件夹复制到 C:\\Program Files\\Common Files\\VST3，按系统提示替换同名插件。',
            '打开宿主并加载已有 QQ Daddy ARA 事件，核对插件版本 1.4.56。独立程序继续从已有安装目录中的 QQ Daddy.exe 打开。',
            '主页、工程迁徙、拆分分轨和音频转 MIDI 的用法见同目录用户使用说明书。']
        en = [
            'This folder updates the Windows ARA in an existing Full installation to 1.4.56. A first-time installation requires the Full installer. This preview delivery includes the ARA update.',
            'Save projects and exit hosts using the plug-in. Copy the entire QQ Daddy.vst3 bundle to C:\\Program Files\\Common Files\\VST3 and replace the matching bundle.',
            'Open the host and an existing QQ Daddy ARA event. Check that it shows version 1.4.56. Use QQ Daddy.exe in your existing install folder for standalone work.',
            'The adjacent illustrated user guide covers transfer, transcription and separation.']
    else:
        zh = [
            '保存工程并退出使用 QQ Daddy 插件的宿主，然后运行本文件夹内对应版本的 Windows 安装程序。',
            '选择有足够空间的应用目录。安装完成后从所选目录打开 ' + product + '.exe。系统 VST3 组件使用宿主的标准 VST3 目录。',
            '打开同目录的《用户使用说明书》，按首页示例试用。']
        en = [
            'Save your projects and quit hosts using QQ Daddy. Run the Windows installer for this edition.',
            'Choose an application directory with sufficient space. Open ' + product + '.exe from that directory. The system plug-in uses the standard VST3 location.',
            'Open the illustrated user guide in this folder to try the examples.']
    if kind == 'installer':
        zh += ['macOS 14 或更高版本的 Apple 芯片和 Intel Mac 使用同一个 Universal 包。先退出所有音频宿主，解压 Lite 版 ZIP，双击 Install QQ Daddy Lite。确认安装文件夹，点「安装」。如需更改上次的目录，点「更改」。',
               '安装后在所选目录打开 QQ Daddy.app。完整版和 Lite 使用同一个应用名称，安装到相同目录会替换原版本。安装器采用本地签名，未经 Apple 公证。']
        en += ['On macOS 14 or later use one Universal ZIP for both Apple silicon and Intel. Close all audio hosts, unzip Lite, open Install QQ Daddy Lite and click Install. Use Change to choose a different folder.',
               'Open QQ Daddy.app in the selected folder. Both editions use this application name and replace one another in the same folder. The installer is ad hoc signed and has not been notarized by Apple.']
        if product == 'QQ Daddy':
            zh = ['保存工程并退出 DAW、QQ Host 及 QQ Daddy。请按自己的操作系统选择下方步骤。',
                  'Windows 首次安装分两步。① 运行 QQ Daddy 本体安装程序（文件名带产品版本号），选择安装目录。② 运行 QQ Daddy Resources 安装程序，选择分轨引擎和模型的位置，可选另一块硬盘。请使用本版两个安装程序，它们各自记住上次选择的文件夹，也能点「浏览」修改。',
                  '请保留 Resources 安装程序旁的 StemResources 数据文件夹。安装程序会自动读取、合并和校验文件，不必手动解压或运行脚本。建议在资源盘预留至少 15 GB 可用空间。',
                  'Windows 日常升级只需运行本体安装程序，保留原目录。只有首次安装、分轨资源更新或缺失时，才需要运行 Resources。不要先卸载旧版。自己下载的模型留在原处。',
                  'macOS 14 及以上的 Apple 芯片和 Intel Mac 共用 Universal 包。首次安装请优先解压文件名带 Complete 的 ZIP，双击 Install QQ Daddy Complete，分别选择应用目录和分轨资源目录后点「安装」。本体、插件和分轨资源会一起装好，无需再装更新包。',
                  '如果拿到的是分开的本体和 Resources，请把两个 ZIP 解压到同一个文件夹。若附带 StemResources 文件夹，请把它留在安装器旁。双击 Install QQ Daddy。若只提示「已准备好」，再运行另一个安装器。两个位置各自记忆，可以分盘。资源目录内会创建 QQ Daddy Resources。找不到配套数据时，点「选择安装数据」指定另一个解压后的安装器或 StemResources 文件夹。',
                  '更新 Mac 本体时只下载普通 Universal 本体包。保留上次的目录，点「安装」即可复用兼容资源。点「更改」可另选目录。只有资源缺失或有新版本时才需要 Resources。安装完成后，从所选位置打开 QQ Daddy.app。安装器采用本地签名，未经 Apple 公证。',
                  '打开 QQ Daddy，在「拆分分轨」中选择基础模型，即可使用。可选模型在软件内按需下载。']
            en = ['Save projects and quit the DAW, QQ Host and QQ Daddy. Follow the instructions for your platform.',
                  'On Windows, first run the QQ Daddy application installer. Then run QQ Daddy Resources Setup from this release. The installers remember separate destinations, even on different drives. Use Browse to change it.',
                  'Keep the StemResources data folder next to Resources Setup. The installer joins and checks the files automatically. Leave at least 15 GB free on the resource drive.',
                  'For normal Windows updates, install only the application in the existing directory. Run Resources on first installation, for a resource update or to replace missing data. Do not uninstall first. Your own optional models stay in place.',
                  'On macOS 14 or later the Universal installer selects Apple silicon or Intel automatically. For a first installation, unzip Complete and open Install QQ Daddy Complete. Choose the app and resource destinations independently and click Install. The application, plug-ins and stem resources install together.',
                  'With separate downloads, extract both the app and Resources ZIPs to the same folder. Keep StemResources beside them if supplied. Open Install QQ Daddy. If only one part was staged, run the other installer. The two locations are saved separately. Resources go in QQ Daddy Resources under the selected folder. Use Locate installer data to select the companion installer or StemResources folder.',
                  'For an application update, download only the Universal app installer. Keep the previous folder to reuse compatible resources or use Change to select a new one. Obtain Resources only if missing or updated. Launch QQ Daddy.app from the chosen folder. The installer is ad hoc signed and has not been notarized by Apple.',
                  'Open QQ Daddy and choose a base model in Stem Separation. Optional models can be downloaded as needed.']
    def steps(rows):
        def numbered(items):
            return '<ol>' + ''.join('<li>' + escape(r) + '</li>' for r in items) + '</ol>'
        if kind != 'installer':
            return numbered(rows)
        full = product == 'QQ Daddy'
        start = ('<p>' + escape(rows[0]) + '</p>') if full else ''
        boundary = 4 if full else 3
        return (start + '<h2>macOS · Universal</h2>' + numbered(rows[boundary:])
                + '<h2>Windows</h2>' + numbered(rows[1 if full else 0:boundary]))
    bundle = '<strong>' + escape(AGENT_BUNDLE_FILENAME) + '</strong>'
    edition_folder = 'Lite版' if product == 'QQ Daddy Lite' else '完整版'
    zh_agent = (f'<h2>把 QQ Daddy 交给 Agent 使用</h2><p>打开下载资料中的「{edition_folder}」文件夹，'
                f'将 {bundle} 整个拖进 Agent 对话框，再告诉它你想做什么。你只需拖这一个文件，解压和读取示例由 Agent 完成。</p>')
    zh_agent += '<h2>Ableton Live 首次连接</h2><p>第一次实时操作 Ableton Live，请先按任务配置。查看轨道或调音量时，把本体随附的「宿主扩展 → Ableton Live → AbletonMCP」复制到 Live 实际用户库下的 Remote Scripts，重开 Live，在控制表面选择 AbletonMCP（9877）。在 Live 里加载 VST3 或写 MIDI，可另装 <a href="https://producer-pal.org/installation/codex-cli">Producer Pal</a>（3350），需要 Max for Live。请让 Agent 读 ZIP 里的「01-Ableton Live 首次连接.md」逐步检查。离线读 .als 无需安装这两项。</p>'
    en_agent = (f'<h2>Use QQ Daddy with an agent</h2><p>In your {escape(product)} download folder, '
                f'drag {bundle} into the chat and tell the agent what you want to do. '
                'The agent can unpack the ZIP and read the example project.</p>')
    en_agent += '<h2>Connecting to Ableton Live</h2><p>For live track inspection or volume changes, copy the bundled AbletonMCP folder into Remote Scripts in your actual Live User Library, restart Live and select AbletonMCP as a Control Surface (9877). For live VST3 loading and MIDI writing, install <a href="https://producer-pal.org/installation/codex-cli">Producer Pal</a> separately (3350, Max for Live required). Ask the agent to follow the Ableton Live guide in the ZIP. Offline .als reading needs neither extension.</p>'
    return ('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>' + product + ' · 安装说明</title><style>body{max-width:780px;margin:32px auto;padding:0 22px;'
            'font:17px/1.7 "Segoe UI","Microsoft YaHei UI",sans-serif;color:#262824;background:#f6f4ef}li{margin:.7em 0}'
            'h1,h2{line-height:1.3}h2{border-top:1px solid #ac9d85;padding-top:24px}a{color:#79491f}</style>'
            '<p>' + product + (' · Windows / macOS · ' if kind == 'installer' else ' · Windows · ') + escape(version) + '</p><h1>安装与首次打开</h1>' + steps(zh)
            + '<a href="用户使用说明书.html">打开图文使用说明书 / Open user guide</a>'
            + zh_agent + '<a href="用户使用说明书.html#agent">用随包的 Cubase 工程试一次 / Try the Cubase example</a>'
            + '<section lang="en"><h2>Installation and first launch</h2>' + steps(en) + en_agent + '</section></html>')


def agent_guide(lite, product, version):
    guide = (MANUALS / AGENT_GUIDE_FILENAME).read_text(encoding='utf-8')
    opening, chapters = guide.split('\n## ', 1)
    purpose = opening.split('\n', 1)[1].strip()
    sections = ('## ' + chapters).split('\n## ')
    content = []
    for index, section in enumerate(sections):
        section = section if index == 0 else '## ' + section
        if lite and section.startswith('## 拆分分轨'):
            continue
        if lite and section.startswith('## 找到接口'):
            section = ('## 找到 Lite 接口\n\n在 Lite 程序目录运行。用文件属性确认产品为 QQ Daddy Lite，再用下列命令获取版本与离线音源操作。'
                       '含中文路径的 JSON 请求可存为 UTF-8 的 request.json，再交给 CLI。\n\n'
                       '```powershell\n$qq = (Resolve-Path -LiteralPath ".\\QQ Daddy CLI.exe").Path\n'
                       '\'{"op":"instrument.help"}\' | & $qq --project-api -\n```\n')
        if lite:
            if index == 0:
                section = section.replace("$expectedEdition = 'QQ Daddy'", "$expectedEdition = 'QQ Daddy Lite'")
                section = section.replace('82903194-D52C-4127-ACA4-CC925EC33C11', '00482BD6-5A84-41EB-9E51-BA5A42770837')
            section = '\n'.join(line for line in section.splitlines() if 'stems.models' not in line)
            section = section.replace('D:/Program Files/QQ Daddy/QQ Daddy CLI.exe', 'D:/Program Files/QQ Daddy Lite/QQ Daddy CLI.exe')
            section = section.replace('D:\\Program Files\\QQ Daddy\\QQ Daddy CLI.exe', '.\\QQ Daddy CLI.exe')
            section = section.replace(r'D:\\Program Files\\QQ Daddy\\QQ Daddy CLI.exe', r'<Lite目录的绝对路径>\\QQ Daddy CLI.exe')
            section = re.sub(r'macOS 使用 `[^\n]+?\-project-api -`。', '', section)
            section = section.replace('Windows 示例使用默认安装目录；支持自选路径的客户端把 `command` 换成实际 CLI 路径。',
                                      '将下例的占位路径替换为 Lite 文件夹内 CLI 的绝对路径。')
        content.append(section.rstrip())
    edition = ('Lite 支持工程迁徙、音频转 MIDI、后台离线读写、独立渲染、监听和实验性实时 MCP。Lite 不含拆分分轨。'
               if lite else '完整版支持工程迁徙、音频转 MIDI、后台离线读写、独立渲染、监听和实验性实时 MCP。安装对应模型后可用 CLI 的 `stems.models` 和 `stems.split` 拆分分轨。')
    first, rest = purpose.split('\n', 1)
    return f'# {product} · Agent 使用指南\n\n{first}\n\nWindows / macOS {version}。{edition}\n{rest}\n\n' + '\n\n'.join(content) + '\n'


def write_docs(edition, version, kind, destination):
    lite = edition == 'lite'
    product = 'QQ Daddy Lite' if lite else 'QQ Daddy'
    destination.mkdir(parents=True, exist_ok=True)
    for name, text in [('安装说明.html', install_guide(kind, product, version)),
                       ('用户使用说明书.html', user_manual(lite, product, version)),
                       (AGENT_GUIDE_FILENAME, agent_guide(lite, product, version) + ('\n## macOS CLI\n\n在终端执行 `"/Applications/QQ Daddy.app/Contents/MacOS/QQ Daddy CLI" --check-runtime`，核对版本与 edition。使用 `--project-api request.json` 可执行 UTF-8 请求。\n' if kind == 'installer' else ''))]:
        (destination / name).write_text(text, encoding='utf-8')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('edition', choices=['full', 'lite'])
    p.add_argument('version')
    p.add_argument('kind', choices=['update', 'desktop-update', 'portable', 'installer'])
    p.add_argument('destination', type=Path)
    write_docs(**vars(p.parse_args()))
