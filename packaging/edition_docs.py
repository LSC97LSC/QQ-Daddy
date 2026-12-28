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
        zh += ['macOS 用户在“关于本机”查看芯片，Apple 芯片选 Apple Silicon，Intel 处理器选 Intel。打开对应的 PKG。分卷交付时，将同一架构的所有分卷与 Mac 安装助手放入同一文件夹，解压并运行助手。',
               'Mac 将所选版本装入 /Applications/QQ Daddy.app。完整版与 Lite 共用此应用位置，使用前请退出音频宿主。']
        en += ['On macOS, check About This Mac and choose Apple Silicon or Intel. Open the matching PKG. For a split package, keep all parts together, unzip the Mac installer helper and run it.',
               'macOS installs the selected edition in /Applications/QQ Daddy.app. Both editions use this application path. Quit your audio host before installing.']
        if product == 'QQ Daddy':
            zh[1:1] = ['Windows 首次安装需同时取得本体安装器和 StemResources 文件夹。把两者放在同一目录，保持文件夹内的 ZIP 原样。将两者复制到离线电脑也可以安装。',
                        '更新完整版先只下载本体，选择原目录，不要卸载旧版。兼容的资源会自动复用。提示缺件时，只取列出的文件放到安装器旁的 StemResources 文件夹，再重试。可选模型从「拆分分轨」单独下载。']
            en[1:1] = ['For the first Windows install, keep Setup beside the entire StemResources folder. Leave the ZIPs intact. Both can be copied to an offline computer.',
                        'To update Full, get only the application and reuse the original folder without uninstalling. Fetch only missing files listed by Setup into the adjacent StemResources folder. Optional models are available from Stem Separation.']
            zh[0] = '保存工程并退出 DAW、QQ Host 及 QQ Daddy。'
            zh[3] = '运行 Windows 本体安装程序。' + zh[3]
            en[0] = 'Save projects and quit the DAW, QQ Host and QQ Daddy.'
            en[3] = 'Run the Windows application installer. ' + en[3]
            zh.append('如使用分开交付的 Mac 完整版，首次安装先打开对应架构的分轨资源 PKG，再打开本体 PKG。升级时先安装本体，已有资源通过检查即可复用。')
            en.append('For a two-part Mac Full release, install the matching stem package before the app on first use. On updates start with the app. Compatible resources are reused.')
    def steps(rows):
        return '<ol>' + ''.join('<li>' + escape(r) + '</li>' for r in rows) + '</ol>'
    bundle = '<strong>' + escape(AGENT_BUNDLE_FILENAME) + '</strong>'
    edition_folder = 'Lite版' if product == 'QQ Daddy Lite' else '完整版'
    zh_agent = (f'<h2>把 QQ Daddy 交给 Agent 使用</h2><p>打开下载资料中的「{edition_folder}」文件夹，'
                f'将 {bundle} 整个拖进 Agent 对话框，再告诉它你想做什么。你只需拖这一个文件，解压和读取示例由 Agent 完成。</p>')
    en_agent = (f'<h2>Use QQ Daddy with an agent</h2><p>In your {escape(product)} download folder, '
                f'drag {bundle} into the chat and tell the agent what you want to do. '
                'The agent can unpack the ZIP and read the example project.</p>')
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
    edition = ('Lite 支持工程迁徙、音频转 MIDI、后台读写、实时 MCP、独立渲染和监听。Lite 不含拆分分轨。'
               if lite else '完整版支持工程迁徙、音频转 MIDI、后台读写、实时 MCP、独立渲染和监听。安装对应模型后可用 CLI 的 `stems.models` 和 `stems.split` 拆分分轨。')
    first, rest = purpose.split('\n', 1)
    return f'# {product} · Agent 使用指南\n\n{first}\n\nWindows {version}。{edition}\n{rest}\n\n' + '\n\n'.join(content) + '\n'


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
