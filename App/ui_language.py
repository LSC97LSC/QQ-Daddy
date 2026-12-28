"""English UI messages. Filenames, track names and diagnostic details stay intact."""
import re

EN = {
    '原生 SONG · 选择宿主保存的模板。按顺序匹配。每条乐器轨需独立片段，每条音频轨需一个独立 WAV 占位。':'Native SONG · Match tracks in order. Use a host-saved template with independent instrument parts and one WAV placeholder per audio track.',
    '选择宿主保存的 SONG 模板':'Choose a host-saved SONG template',
    '正在匹配原生 SONG 模板和乐器轨…':'Matching the native SONG template to instrument tracks…',
    '正在逐音核对原生 SONG 副本…':'Verifying each note in the native SONG copy…',
    '正在等待 Windows 释放临时工程，稍后自动重试…':'Waiting for Windows to release the temporary file. Retrying automatically…',
    'ACE → DAWproject · 片段增益与推子、主输出合并为轨道电平，片段间的差值写入 WAV。保留静态声像。未迁徙音源、效果器、自动化、CC 和路由。':'ACE to DAWproject combines clip, track and master gain on the channel and renders relative gain differences. Static pan is included. Instruments, effects, automation, CC and routing are omitted.',
    '将淡化写入音频':'Render fades into audio',
    '适用于 Studio One 等未读出淡化的情况。音频块仍可移动，原淡化手柄不可编辑。':'For DAWs that skip fades, including some Studio One imports. Clips stay movable. Fade handles are flattened.',
    '保留片段淡化时长。若接收软件忽略淡化，请勾选下方选项后重新转换。':'Export fade lengths on clips. If the receiving DAW skips fades, enable the option below and export again.',
    '正在将淡化写入独立音频片段…':'Rendering fades into separate audio clips…',
    '渐入渐出已按时长用平滑 S 曲线写入音频。片段可移动，原淡化手柄不可编辑。请勿重复添加淡化。':'Smooth S-curve fades are in the audio. Clips stay movable. Do not add the same fades again.',
    '已写入片段淡化时长。若接收软件忽略淡化，请重新转换并勾选「将淡化写入音频」。':'Fade lengths were saved on clips. If ignored, export again with Render fades into audio enabled.',
    'Pro Tools 原生工程 (.ptx) · 试用':'Pro Tools session (.ptx) · Experimental',
    '原生 PTX 试用 · 仅音频。请连同 Audio Files 一起交付。Pro Tools 12.5 尚待实机验证，可另存 AAF 备用。':'Experimental audio PTX. Include Audio Files. Pro Tools 12.5 opening is unverified. Keep an AAF as backup.',
    'PTX 12 → ACE · 保留 Audio Files。可编辑淡化、推子和片段增益，音量变化写入音频。':'PTX 12 to ACE. Keep Audio Files. Editable fades, faders and clip gain. Level changes are printed.',
    'PTX 12 · 保留 Audio Files。淡化、音量和可识别的声像写入新音频，AAX 插件跳过。':'PTX 12. Keep Audio Files. Fades, levels and supported pan are printed. AAX plug-ins are omitted.',
    '请重新选择输入和输出格式。':'Choose the input and output formats again.',
    '将已保存的工程拖入窗口，选择输出格式。Logic 请拖入整个 .logicx 文件夹。试用方向请先检查音符、片段与媒体。':'Drop a saved project or the entire .logicx folder. Choose the output format. Check notes, clips and files.',
    '新文件写入独立目录，原工程保持不变。通用迁徙不还原音源、效果器、自动化与路由。':'New folder, original untouched. Generic transfers omit instruments, FX, automation and routing.',
    '试用迁徙 · 尽量保留音符与 WAV 片段。请查看转换报告并在目标软件打开核对。':'Experimental transfer of notes and WAV clips. Check the report and open the result in your DAW.',
    '仅迁徙音频。先打开 Project.aaf，奇数轨左、偶数轨右。Editable.aaf 用于测试可编辑参数。':'Audio only. Open Project.aaf first and pan odd tracks left, even right. Editable.aaf tests editable levels and fades.',
    '请使用从 Pro Tools 导出的音频 AAF。支持内嵌 WAV、PCM 及同目录 WAV，PTX 12 请直接选择工程。':'Choose audio AAF exported from Pro Tools. Embedded WAV, PCM and local WAV media. Choose the PTX directly for Pro Tools 12.',
    '仅导出 WAV 片段。需要保留 MIDI 时，请选 CPR 或 NPR。':'WAV clips only. Choose CPR or NPR to keep MIDI.',
    '仅迁徙 MIDI 音符，音频不会写入。':'MIDI notes only. Audio will be omitted.',
    '完成':'Done',
    '输入格式':'Input format', '自动识别':'Auto-detect',
    '工程文件夹（只读检查）':'Project folder (inspect only)',
    '选择工程文件夹…':'Choose project folder…', '选择工程文件…':'Choose project file…',
    'Fender Studio 会话文件':'Fender Studio session file',
    '请选择新的 JSON 文件保存报告。':'Choose a new JSON file for this report.',
    '保存读取报告…':'Save read report…',
    '选择原生会话文件夹…':'Choose session folder…',
    '未识别此工程，可保存读取报告。':'Unrecognized layout. You can save a read report.',
    '报告只含格式特征、状态和计数。原工程保留在本机。':'The report contains format information, status and counts only. Your project stays on this computer.',
    '请直接选择要检查的单个工程文件。':'Choose the individual project file to inspect.',
    '所有文件':'All files',

    '读取原生工程（只读）': 'Inspect native project (read-only)',
    '点击「检查源工程」查看轨道和音符。': 'Choose Inspect Source to view tracks and notes.',
    '正在读取原生工程…': 'Reading native project…',
    '直接读取已保存的原生工程。本版可检查内容，暂不提供跨格式输出。': 'Read the saved native project directly. Cross-format output is not available for this input.',
    '请选择支持的工程文件或轨道存档。': 'Choose a supported project or track archive.',
    '检查完成': 'Inspection complete',
    '轨道': 'Tracks',
    '剪辑': 'Clips',
    '音符': 'Notes',
    '标记': 'Markers',
    '设备': 'Devices',

    '工程迁移':'Project transfer', '鼓拆五轨':'Drum separation', '返回主页':'Home',
    '深色':'Dark', '浅色':'Light', '复制':'Copy', '粘贴':'Paste', '全选':'Select all',
    '分轨模型':'Separation model', 'MDX23C 五轨':'MDX23C five stems',
    'MDX23C 六轨':'MDX23C six stems', 'Ride 和 Crash 合并为镲片。':'Ride and crash are combined into Cymbals.',
    '迁徙工程':'Project transfer', '音频转MIDI':'Audio to MIDI', '拆分分轨':'Stem separation', '鼓分轨':'Drum stems',
    '整曲多轨':'Full-song stems', '人声与纯伴奏':'All vocals and instrumental',
    '卡拉 OK（伴奏保留和声）':'Karaoke (keep backing vocals)', '分轨类型':'Separation type',
    '运算设备':'Processing device', '自动':'Auto', '开始':'Start', '取消':'Cancel',
    '合并 Ride 和 Crash 为一条镲片轨':'Combine ride and crash into one cymbal stem',
    '拖入 WAV / MP3 或选择…':'Drop a WAV or MP3 or browse…', '选择 WAV / MP3':'Choose a WAV or MP3',
    '等待选择 WAV / MP3':'Waiting for a WAV or MP3', '已选择音频，点击开始拆分':'Audio selected. Click Start to separate.',
    '正在拆分':'Separating', '正在取消…':'Cancelling…','已取消，可以再次开始':'Cancelled. Ready to start again.',
    '请输入有效的时间数值':'Enter a valid time.', '请先选择工程速度图':'Choose a project tempo map first.',
    '分轨已保存':'Stems saved', '开始扒谱':'Transcribe audio', '工程速度图（CPR／NPR／MIDI，选填）':'Project tempo map (CPR / NPR / MIDI, optional)',
    '工程片段起点（秒）':'Clip start in project (s)', '源音频偏移（秒）':'Source trim (s)',
    '对齐容差（毫秒）':'Snap tolerance (ms)',
    '拖入鼓轨 WAV 或选择…':'Drop WAV or browse…',
    '底鼓 · 军鼓 · 通鼓 · 踩镲 · 镲片':'Kick · Snare · Toms · Hi-hat · Cymbals',
    '等待选择鼓轨 WAV':'Waiting for a drum WAV', '选择鼓轨 WAV':'Choose a drum WAV',
    '请一次选择一个 WAV 或 MP3 文件':'Select one WAV or MP3 file at a time', '请选择可读取的 WAV 或 MP3 文件':'Choose a readable WAV or MP3 file',
    '正在拆分鼓轨':'Separating drums', '五条鼓轨已保存':'Five drum stems saved', '拆分失败':'Separation failed',
    '歌曲或分轨 WAV':'Song or stem WAV', '已有 Prism 原稿（选填）':'Saved Prism archive (optional)',
    '同起点节拍参考（选填）':'Aligned beat-reference WAV (optional)', '输出文件夹':'Output folder',
    '选择…':'Browse…', '原生核对工程':'Native review project', '仅 MIDI 和核对文件':'MIDI and review files only',
    '打开谱面…':'Open score…', 'QQ 谱面':'QQ score',
    '请选择 WAV、Prism 归档或 QQ 谱面':'Choose a WAV, Prism archive or QQ score',
    '无法打开谱面':'Could not open the score', '请选择 WAV 和输出文件夹。':'Choose a WAV and an output folder.',
    '正在读取音频和谱面…':'Reading audio and transcription…', '谱面已保存':'Score saved',
    '扒谱未完成':'Transcription failed', '任务仍在运行':'Task in progress',
    '请等待处理结束后关闭窗口。':'Wait for processing to finish before closing the window.',
    '在 ACE 与 DAW 之间继续剪辑':'ACE Studio & DAW Project Transfer',
    '工程迁移说明':'Project transfer',
    '在 ACE Studio 与 Cubase、Nuendo 之间迁移工程时，将已保存的工程拖入此窗口，选择输出格式，再点击「开始转换」。':'To transfer a project between ACE Studio and Cubase or Nuendo, drop the saved project into this window, choose an output format and click Convert.',
    '把 ACE 工程转给 Studio One 或 Fender Studio Pro 时，输出格式选「Steinberg 轨道存档 (.xml)」。两款软件都支持导入这种 XML。':'To transfer an ACE project to Studio One or Fender Studio Pro, choose Steinberg track archive (.xml). Both applications support importing this format.',
    '也可以把源工程路径和目标格式交给 Agent。Agent 能在后台迁移工程或读写已保存的工程参数，无需打开此窗口。':'You can also give an agent the source path and the format you want. The agent can transfer projects or read and edit saved project settings with this window closed.',
    '下次不再显示':"Don't show this at startup", '知道了':'Got it',
    '跟随输入':'Same as input', '输出格式':'Output format', '源工程或轨道存档（可直接拖入窗口）':'Source project or track archive (drop a file here)',
    '输出位置':'Output folder', '选择文件…':'Browse file…', '选择目录…':'Browse folder…',
    '开始转换':'Convert', '检查源工程':'Inspect source', '打开结果目录':'Open output folder',
    'Nuendo 工程 (.npr)':'Nuendo project (.npr)', 'Cubase 工程 (.cpr)':'Cubase project (.cpr)',
    'Steinberg 轨道存档 (.xml)':'Steinberg track archive (.xml)', 'ACE Studio 工程 (.acep)':'ACE Studio project (.acep)',
    'NPR 可直接在 Nuendo 打开，含配乐轨道和剪辑。':'Open the NPR directly in Nuendo to edit the score.',
    'CPR 可直接在 Cubase 打开，含配乐轨道和剪辑。':'Open the CPR directly in Cubase to edit the score.',
    ' 新建工程内含色盘；写回已有来源时按其色盘取色。':' New projects embed a palette. Writeback uses the source palette.',
    'SONG 可转音符和工程目录内的简单 WAV 片段，保留淡化时长。请保留原始媒体并检查跳过项。':'SONG: notes and simple WAV events inside the project folder, including fade durations. Keep source media and review skipped events.',
    'Studio One 用「文件 → 打开」读取此 XML。Fender Studio Pro 可在「Import Files」模板中导入。两者对淡化、标记颜色和 VST3 状态的还原仍待验证。':'In Studio One, choose File → Open. In Fender Studio Pro, drop the XML into the Import Files template. Fades, marker colors and VST3 states still need testing in both applications.',
    'ACEP 可直接在 ACE Studio 打开。原始 WAV 和视频保留在现有位置。':'Open the ACEP in ACE Studio. The project references your existing WAV and video files.',
    'CPR / NPR 可直接打开。Cubase 和 Nuendo 可将 XML 轨道加入已有工程，并使用目标工程的色盘。Nuendo 可使用随附的自定义配色底板。':'CPR and NPR open directly. Cubase and Nuendo can import XML tracks into an existing project using its palette. In Nuendo, custom colors are available in the supplied palette project.',
    '反向转换：将非默认淡化写入独立音频（这些淡化不再可编辑）':'DAW to ACE: render non-default fades into audio files (those fades become fixed)',
    '只迁移可用的静态混音和剪辑（自动化、不兼容处理等列入报告，声音可能改变）':'Transfer compatible static mix settings and edits; report unsupported processing and automation',
    '仅保存可提取的 VST3 预置，打开 ACE 工程时只载入剪辑和电平':'Save recoverable VST3 presets separately; load only clips and levels in ACE',
    '就绪 · 读取已保存的工程':'Ready · Reads saved projects', '已选择工程 · 可开始转换':'Project selected · Ready to convert',
    '请一次选择一个工程文件':'Select one project at a time.', '请选择 .cpr、.npr、.acep 或 .xml 文件':'Select a .cpr, .npr, .acep or .xml file.',
    '选择转换源文件':'Choose a source project', '选择输出目录':'Choose an output folder', '工程与轨道存档':'Projects and track archives',
    'Nuendo 工程':'Nuendo projects','Cubase 工程':'Cubase projects','ACE 工程':'ACE projects','Steinberg 轨道存档':'Steinberg track archives',
    '请选择文件':'Select a file','请选择已保存的 .acep、.npr、.cpr 或轨道存档 .xml。':'Select a saved ACEP, NPR, CPR or track archive XML.',
    '请选择 .cpr、.npr 或轨道存档 .xml。':'Select a CPR, NPR or track archive XML.', '方向不匹配':'Incompatible source format',
    '正在转换…':'Converting…', '正在转换':'Conversion in progress','请等待转换结束，避免留下不完整文件。':'Wait for the conversion to finish before closing.',
    '检查通过，可以开始转换。':'Source checked and ready to convert.', '检查通过':'Source checked','存在不支持内容':'Unsupported content found',
    '检查未完成':'Could not inspect source', '转换未完成':'Conversion incomplete', '未完成 · 请查看日志':'Incomplete · See the log',
    '原生工程未生成 · 可导入轨道 XML':'Native project unavailable · Track archive available',
    '轨道 XML 已就绪':'Track archive available','完整原因见窗口日志。':'See the log for details.',
    '正在离线读取已保存的 ACE 工程…':'Reading the saved ACE project…','正在生成原生可编辑 XML…':'Writing the editable track archive…',
    '正在建立原生轨道、片段、媒体池和调色板…':'Writing tracks, events, the media pool and the project palette…',
    '另一个工程正在转换，请等它完成后再开始。':'Another conversion is running. Wait for it to finish.',
    '存在未渲染的 MIDI/歌声/乐器轨，请先转换成音频。':'Render MIDI, singing and instrument tracks to audio first.',
    '存在尚未支持的非默认 S 形淡化。':'The project contains a non-default S-curve.',
    '轨道存档按目标工程的调色板显示。要使用随附色盘，请在配色底板中导入 XML。':'The destination controls XML colors. Import into the supplied palette project to use its colors.',
    'VST3 传递完整状态；外部采样/脉冲文件、许可证、插件版本差异需目标宿主自行满足。':'VST3 state is included. The receiving host still needs compatible plug-ins, licenses and external assets.',
    '当前版本只支持固定速度。':'This version requires a constant tempo.',
    '当前版本只支持 4/4。':'This version requires a 4/4 time signature.',
    'XML 没有速度表；以 120 BPM 建立 ACE，音频保持绝对秒位置。':'No tempo map in the XML. ACE will use 120 BPM; audio positions remain in absolute time.',
    '当前版本要求项目采样率 48 kHz。':'Set the project sample rate to 48 kHz.',
    '含视频的工程仅支持已校准的 24 fps 时间基。':'Video projects require a 24 fps timebase.',
    '读取已保存的轨道存档内容；不迁移主输出处理和音频设备路由。':'Reading saved tracks. The archive does not carry master processing or hardware routing.',
    '没有可迁移的音频、视频或范围标记。':'No compatible audio, video or marker tracks found.',
}
PATTERNS = [
    (r'(.+)：轨道推子 (.+) → (.+) dB，片段补偿 (.+) dB。',r'\1 · Fader \2 → \3 dB, clip compensation \4 dB.'),
    (r'(.+)：补偿会改变推子前插件的输入电平，请试听核对。',r'\1 · Compensation affects pre-fader plug-in input levels. Check playback.'),
    (r'(.+)：片段增益达到可编辑边界，余下 (.+) dB 写入独立浮点 WAV。',r'\1 · Clip gain reached its limit. A separate float WAV carries the remaining \2 dB.'),
    (r'(.+)：轨道增益超出 ACE 的 -70 至 \+6 dB 范围。',r'\1 · Track gain is outside the ACE range of -70 to +6 dB.'),
    (r'当前版本需要单声道或双声道 PCM、FLOAT 或 MP3 音频：(.+)',r'Use mono or stereo PCM, float or MP3 audio for \1.'),
    (r'完成 · (\d+) 条音轨 / (\d+) 个片段',r'Complete · \1 audio tracks / \2 clips'),
    (r'音轨 (\d+) · 音频块 (\d+) · 视频 (\d+) · 标记 (\d+)',r'Audio tracks: \1 · Audio clips: \2 · Video: \3 · Markers: \4'),
    (r'正在直接读取 (.+) 中保存的轨道、媒体和混音设置…',r'Reading tracks, media and mix data from \1…'),
    (r'正在离线生成 (.+) 工程…',r'Creating the \1 project…'),
    (r'已回读 (\d+) 条轨道和 (\d+) 个片段及标记。',r'Verified \1 tracks and \2 events and markers.'),
    (r'引用素材 (\d+/\d+)：(.+)',r'Referencing media \1: \2'),
    (r'准备音频 (\d+/\d+)：(.+)',r'Preparing audio \1: \2'),
    (r'复用音频 (\d+/\d+)：(.+)',r'Reusing audio \1: \2'),
    (r'文件回读通过：(\d+) 个音频块、(\d+) 个标记、(\d+) 个工程内 VST3 插入。',r'Verified \1 clips, \2 markers and \3 VST3 inserts.'),
    (r'已单独保存 (\d+) 个总线插入预置。',r'Saved \1 bus insert presets.'),
    (r'已离线回读 (\d+) 条轨道、(\d+) 个片段/标记；已改动 (\d+) 个片段/标记。',r'Verified \1 tracks and \2 events/markers; updated \3.'),
    (r'请用“打开结果目录”找到 (.+)，在 DAW 中导入轨道存档。',r'Use Open output folder to locate \1, then import it as a track archive in your DAW.'),
]
PREFIX = {'此输出格式需要以下源文件：':'This format requires ', '本次选择已生效，偏好保存失败：':'Applied for this session. Could not save preferences: ',
          '工程已保存：':'Project saved: ', '转换完成：':'Conversion complete: ','轨道数据已生成：':'Track data saved: ',
          '缺少音频：':'Missing audio: ','缺少视频：':'Missing video: ','媒体缺失或重定位不唯一：':'Missing or ambiguous media: ',
          '已生成的轨道 XML 位于 ':'Track archive saved to ', '片段超出源音频范围：':'Clip extends beyond the source audio: '}


def display(text, language):
    if language!='en' or not text:
        return text
    if text in EN:
        return EN[text]
    if '\n' in text:
        return '\n'.join(display(line, language) for line in text.split('\n'))
    if text.startswith('提示：'):
        return 'Note: '+display(text[3:],language)
    for source,translated in PREFIX.items():
        if text.startswith(source):
            return translated+text[len(source):]
    for pattern,translated in PATTERNS:
        m=re.fullmatch(pattern,text)
        if m:
            return m.expand(translated)
    return text


EN['核对谱面'] = 'Score editor'

EN.update({'打开 A/B 范例':'Open A/B example','Prism 原版参照（选填）':'Original Prism reference (optional)',
           '同时生成 Prism 原版参照':'Generate original Prism reference', '未检测到 Prism 原版插件':'Original Prism plug-in not detected'})

from stem_help import NOTES as STEM_NOTES
EN.update(dict(STEM_NOTES.values()))
EN.update({
    "影视对白、音乐与音效": "Film dialogue, music and effects",
    "去混响与回声": "Reverb and echo",
    "降噪与现场人群": "Noise and crowds",
    "呼吸与声部": "Breaths and voices",
    "相似与差异成分": "Similar and different components",
    "人声优先 · Big Beta 5e": "Vocal priority · Big Beta 5e",
    "纯伴奏优先 · Inst v2": "Instrumental priority · Inst v2",
    "人声与伴奏均衡 · Duality v2": "Vocals and instrumental · Duality v2",
    "主唱、和声、纯伴奏": "Lead, backing and instrumental",
    "去混响 · anvuew": "Dereverb · anvuew",
    "温和去混响 · anvuew": "Gentle dereverb · anvuew",
    "混响与回声 · Fused": "Reverb and echo · Fused",
    "大空间混响 · Big Reverb": "Long reverb · Big Reverb",
    "降噪 · aufr33": "Denoise · aufr33",
    "强降噪 · aufr33": "Strong denoise · aufr33",
    "现场人群 · aufr33 / viperx": "Crowd · aufr33 / viperx",
    "呼吸分离": "Breath separation",
    "温和呼吸分离": "Gentle breath separation",
    "男声与女声 · aufr33": "Male and female voices · aufr33",
    "输出": "Outputs",
    "模型文件": "Model file",
    "下载模型": "Download model",
    "正在下载模型": "Downloading model",
    "模型已就绪": "Model ready"
})

from stem_help import STEM_LABELS
EN.update({v:k for k,v in STEM_LABELS.items()})
