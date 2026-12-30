# QQ Daddy 1.5.54 · Windows 与 macOS DAW MCP 联调包

涉及 RPP 双向迁徙、Logic 配速、SONG 模板音频或 Studio One / Fender Studio Pro 实时操作，先读 [第 17 篇 · 工程迁徙与实时控制](17-工程迁徙与实时控制.md)。已保存的文件优先走 CLI。控制已打开工程时按宿主选择连接方式。

REAPER 7 现场操作先经 host_status 确认连接。首次由 reaper_live_setup 准备自带 Lua，在 REAPER 的动作列表载入并运行。已有动作直接复用。用 reaper_live_read 读取当前工程，支持推子、声像、静音、独奏、播放和停止，以及轨道效果器追加与公开参数调整。操作后回读，不自动保存。完成后 reaper_live_close 断开。无需网络或 MIDI 端口。详见 Agent ZIP [第 20 篇 · REAPER 实时控制](20-REAPER实时控制.md)。

已保存的 REAPER 工程可用 `reaper_render` 调用独立宿主导出主输出。先 check 再 render。无需串接 MIDI 端口。仅查询 Cubase Pattern 位置用 `project_query`，`kind=pattern`。详见 Agent ZIP 第 16 篇。

已保存的 CPR / NPR 用 `midi_parts` 盘点，`edit_midi_parts` 按指纹另存，`diagnose_project` 只读比较统计。对应的离线 MCP 工具为 `project_midi_parts`、`project_edit_midi_parts`、`project_diagnose`。无需连接现场。范围和示例见 Agent 包第 14 篇。 一轨一段且目标 CC 全缺失时可用 `restore_midi_cc` 或 `project_restore_midi_cc`，显式核对两份工程、轨道和音符后仅另存。输出通道保持原样。 已有部分 CC 或片段切分不同，读第 14 篇第 6 节。用 `cpr_restore_cc.py --demo-merge "多片段练习01"` 自测，`--missing-only` 对应 `mode=missing_only`。先检查，冲突即停，只向新副本补缺。

处理已保存的工程，默认使用 CLI 的 `--project-api`。本地 MCP 的 `project_track_tree`、`project_rename_tracks`、`project_add_cc` 也可在宿主关闭时使用。实时控制器提示只适用于联机操作。单轨独立试听时请读取 `fidelity` 并区分文件回读、试听和宿主总线导出。

需要看刚才那一遍时，请 Agent 用 `plugin_display` 的 `history` 核对现有记录。只想听保存的设置时用 `effect`，无需打开宿主或共享现场。只有明确同意缺图时另行试听才用 `prefer_history`。找不到记录时不能断定是静音，也不要反复开窗。

在 Cubase 里交付完整混音时，先用 QQ Daddy 核对工程、左右定位器和输出文件。到“文件 → 导出 → 音频缩混”选择单个输出总线和定位器。看到“开始导出队列”请先收起队列，确认按钮为“导出音频”再继续。导出结束后可以检查 WAV 或 MP3 的时长、声道、峰值与文件完整性。单轨试听无法确认整首混音。

QQ Daddy 可以读取已保存 CPR 的立体声输出总线、插入顺序和最后启用的插件。需要保证经过某个 Limiter 时，请让 Agent 核对插件全名。保存的设置无法证明现场插件已经生效。独立启动 Cubase 14 的单次导出仍在试验，需要可见窗口和事先配置好的 MIDI Remote。发现宿主占用、目录变化、脚本冲突或无法确认队列时，请改用人工单次导出。

Windows Cubase Pro 14.0.41 已在独立测试工程通过 MIDI Remote 完成原生单次导出。适用于已保存工程、唯一 Stereo Out、定位点、48 kHz、24 位交织立体声 WAV。需要可见窗口、已核实的设置和收起的空队列。中文窗口的缩放或布局不同可能无法匹配。Mac 端原生单次导出待实测。启动前先松开 Windows 左右 Alt 或 Mac Option，包括语音输入的快捷键。对确认无任务的队列，Agent 可经同意在独立启动时临时收起。原来收起就不动，原来展开则等测试宿主完全退出再恢复。遇到其他任务、未保存工程或无法确认的设置时停止自动提交。

Agent ZIP · 10 · `prepare_single` → `review_single` → `submit_single` → `collect` · `cubase_mixdown_native` · `open_dialog` · `cubase_mixdown.py` · `mixdown.preflight` / `mixdown.verify` · `cubase_mixdown_preflight`

从已共享的插件实例读取原生数据时，先用 plugin_history_list 核对目标。插件护士 B/C/D 和单段超级压缩可以直接读取曲线。DB-5035 读取已采集的块峰值与衰减。机架读数另需 QQ Host 自身的只读接口，当前 Mac 缺此接口时请直接核对各插件。历史重算后要重播同一段才能确认声音。两版 Agent ZIP 均附第 09 篇。

### Pro Tools 12.5 · 离线 PTX 试读与音频 AAF

ACEP 或 WAV 可生成内嵌 AAF。反向可直接读取 Pro Tools 12 的 PTX 音频剪辑，也可选导出的音频 AAF。先调 ptx_inspect，核对 ptx.skipped、采样率和时间位置。PTX 转 ACE 保留受支持的淡入淡出、推子、声像、剪辑增益和场景标记。音量变化写入新 WAV。其他格式将可识别的淡化、增益和静态声像写进媒体。AAX 插件跳过。使用 transfer_formats、transfer_inspect 和 transfer_project，详见 Agent 指南的 Pro Tools 章节。Pro Tools 无实时控制。用 transfer_project 传 format 为 ptx 从可用音频新建 PTX，保留 Project.ptx 和 Audio Files。工程模板为 2024.10.2，未验证 12.5 打开。已有 PTX 只读。文件已回读，待宿主实测。

这个文件夹让能运行本地工具的 Agent 直接访问 DAW，或在 DAW 关闭时处理已保存的工程。两个版本使用相同的 MCP 功能。这里是独立接口包，保留原来的 QQ Daddy 安装。它不含主程序安装器、分轨权重、音色库或用户工程。

## FL Studio 离线创建与迁徙

使用本版 CLI，对新工程调用 fl_create，音符按 960 PPQ 计时。转换已保存的工程依次调用 transfer_inspect 和 transfer_project，目标选 flp。新建工程采用 FL Studio 20.8.4 基础结构，保留同目录 WAV。示例见 Agent ZIP 中的新建FL工程.json。离线写入无需连接实时控制脚本，仍需在 FL 中验收。

## Logic Pro 离线编辑

只处理 Logic 工程时不必安装宿主扩展。在 Windows 上可直接用本版 CLI。Mac 用户可从「请把这个喂给agent.zip」解压 QQ Daddy Logic.pyz，先用 Python 3.10 或更新版本执行 `python3 "QQ Daddy Logic.pyz" --version`。设置 stdio MCP 时，command 选择 python3 的绝对路径，args 填工具的绝对路径和 `--daw-mcp`。

已有 .logicx 工程用 project_query 读回轨道和音符，再用 project_apply_copy 或 logic_edit_notes 另存副本。logic_create 可创建 MIDI 工程，logic_import 可转换受支持的 DAWproject。操作范例、调用参数和限制都在 Agent 指南的「编辑 Logic Pro 工程」一节。属于实验性离线功能，尚未在 Mac 的 Logic Pro 内验收。两个版本使用同一套接口。

## Cubase 12 的连接

Cubase 12 的实时连接目前只读取和调整当前选中乐器的映射槽位。请先选中已加载音色的轨道，让 Agent 运行 ZIP 内的 `cubase12_read.py`。标签可能与旋钮不符。先确认实际控制项，写入后复查数值，保存后再核对工程。 请从 [11-Cubase 12 实时乐器参数.md](11-Cubase%2012%20实时乐器参数.md) 开始。`host_status` 可用于诊断。`profile=cubase_mapped` 时请改用 `--project-api` 的实时命令，没有 MCP 调音台与插件实例直读。已保存 CPR 仍然优先离线处理。用户已用 Windows Cubase 12.0.70 和 1.5.12 内置脚本完成握手，未选中带音色的乐器轨。具体参数读写和 Mac 实机仍待验证。

## 第一次连接

1. 只需选择与自己版本对应的一个文件夹，保留其中的 CLI 和 _internal。将 mcp.json 中的 qq-daddy-daw 项合并到客户端已有服务配置，或在 MCP 设置中选 stdio，将可执行文件设为本目录下的 QQ Daddy CLI.exe，参数填 --daw-mcp。如果移动目录，需要更新绝对路径。不要双击 CLI 等待窗口。
2. 把「请把这个喂给agent.zip」拖给有本地工具权限的 Agent。告诉它 CLI 的位置，以及你希望操作当前工程还是保存的文件。解压可得到说明和三音示例工程。已有原生 MCP 或第三方服务能完成目标时，直接沿用，避免两条连接同时改同一参数。
3. 第一次可说“只用 list_hosts 和 host_status 检查指定宿主，列出通道，不要改动、播放或录音”。服务清单、真实宿主回执、取音点三者分别确认。宿主没有回执就停在只读诊断。仅测试文件功能时直接用 project_formats 和 project_query，无需任何宿主脚本。

## 选择宿主

- **Cubase、Nuendo**。本机 14 已配置 QQ Daddy MIDI Remote 和各自的两条 loopMIDI 总线。不要重新配置正在使用的宿主。其他机器先按指南在 QQ Daddy 实时 MIDI 连接页指定专用端口并载入本版脚本，也可以运行本目录 CLI 的 --setup-instrument-remote 后按主程序提示核对端口。需要双向回执。实时操作已有插件与加载新插件是两种能力。14 目前只能控制已加载实例，首次加载可通过新建测试工程的已保存音源模板和插入配置完成。
- **Bitwig Studio**。如果已有兼容的 Bitwig MCP Bridge，直接试 host_status。否则将“宿主扩展/Bitwig Studio/bitwig-mcp.bwextension”复制到用户文档中 Bitwig Studio/Extensions。在控制器设置里添加 mxrd / MCP Bridge，启用后检查本机 8181。此包的扩展限制为 127.0.0.1，使用 Bitwig Extension API 18。请避免同时启用两个同名扩展。
### 第一次操作 Ableton Live

先读 ZIP 中的 [01-Ableton Live 首次连接.md](01-Ableton%20Live%20首次连接.md)，按需运行只读检查 live_check.py。请主动向音乐人说明还缺哪些组件。读取已保存的 .als 可直接离线进行。QQ Daddy 实时读取和音量控制需要将随附的 AbletonMCP 安装到 Live 实际用户库并在控制表面启用（9877）。实时新建轨道、加载 VST3 和写入 MIDI 可另装 [Producer Pal](https://producer-pal.org/installation/codex-cli)（3350，需要 Max for Live）。分别握手，核对目标工程。连接失败时请说明下一步，完成配置后继续原任务。

- **Ableton Live**。若已有兼容的 AbletonMCP Remote Script，先复用。否则将“宿主扩展/Ableton Live/AbletonMCP”整个文件夹放到实际 User Library/Remote Scripts 下。在 Live 控制表面选择 AbletonMCP，然后检查本机 9877。使用支持 Python 3 的 Live 版本。使用的是上游 1.5.0 包中的 Remote Script 1.9.0。
- **FL Studio**。将“宿主扩展/FL Studio/QQDaddyMCP”放在用户数据目录 Settings/Hardware 下。创建独立端口 QQ Daddy FL To DAW、QQ Daddy FL From DAW。在 MIDI Settings 给前者选择 QQ Daddy MCP 控制脚本，后者设为输出，两者设相同的端口号。0 号索引为首条普通混音通道，排除 Master。
- **Studio One / Fender Studio Pro**。使用保存文件接口 project_summary → project_query → project_apply_copy 编辑符合条件的 .song 音符、轨道静音、单一速度和简单音频块。transfer_project 输出 song 需传宿主模板和模板指纹。参见 Agent ZIP 第 15、17 篇。实时试验使用独立 Mackie Control 双向端口，host_status → studio_channel 或 studio_transport。仅验证了模拟回执。
- **其他宿主**。能加载 QQ Daddy 监听 VST3 的桌面宿主可尝试 monitor_hosts、list_audio_taps 和 listen_audio。能否实际取音取决于该宿主、插件格式和路由。仅有交换文件时走 project_formats 所列路径。Bitwig .bwproject 当前只读。Studio One / Fender Studio Pro 可离线另存符合条件的 .song，见 Agent ZIP 第 15 篇。Logic Pro、Cubasis 等没有已验证的完整实时控制。

## 实测范围与隐私

Cubase 14.0.41、Nuendo 14.0.40 已在独立测试工程完成音源和效果器参数回读、恢复和音频回传。15、16 仍需实机验收。Bitwig、Live、FL Studio 目前完成协议模拟测试。Bitwig 与 Live 首次连接只试查轨道和设备，在测试副本中确认通道、录音状态和自动化写入关闭，再尝试音量。两者直接与扩展通信，QQ Daddy 只接入当前列明的命令，无需额外运行 Python 或 Node 服务。不提供所有上游工具的透传。

本机端口只供受信任的程序使用。扩展启用时，同一台电脑上的其他程序也可能访问它。停止使用时可禁用相应扩展。不要把端口映射到局域网或互联网。MCP 返回的音频或工程信息会进入所选 Agent 的上下文，遵循客户端的数据处理设置。

## 查看效果器画面并试听 A/B（Windows）

先把与当前安装匹配的「请把这个喂给agent.zip」交给 Agent。更新版本或更换对话时重新提供。普通工程读写优先用离线 CLI。独立取图使用本地 MCP 服务，不必打开 DAW、配置虚拟 MIDI 端口或加载监听插件。

1. 读取 ZIP 第 08 篇。用 render_sources、render_chain 选择已保存 CPR / NPR 的可还原插入，或给 WAV、AIFF、FLAC 添加已授权的立体声 VST3。按槽位和 CID 核实身份。
2. 用 render_display 在独立实例渲染 0.1 到 8 秒，先看全图，再按客户区像素选择区域。对比参数变化时，两次请求保持相同素材、起点、长度和预卷。比较相同处理时刻，区分调参前、处理中、结尾和停止后的图。
3. 先核对每帧有效性、刷新状态及 same_instance_audio。若 audio_fallback 为真，普通渲染得到的音频需单独说明。听取和比较用 listen_render、compare_renders，完成后 release_render。需要保存图片和声音时可用 ZIP 中的 display_preview.py。
4. 图片来自离线实例。未保存的改动、实时宿主和过去的冻结历史无法由此取回。参数和专用测量数据优先，静止、过期或空白图都不能当作零值。

## 不播放工程，先在内存里试听一个片段

当音乐人想知道“加这个效果会怎样”，可先对**已保存的单轨或音频文件**做 A/B 试听。QQ Daddy 会在独立进程里加载这台电脑上的音源和效果器，把选定区间放进内存。Cubase 可以关闭，播放头不会移动。无需安装 QQ Daddy 监听 VST3、连接 MIDI 端口或先做 host_status 检查。仅选择音乐人信任的本机工程、预置和插件。第三方音源仍需本机有对应版本、授权和采样库。

如果问题是“我刚才在 Cubase 里改完，现在总线里究竟是什么声音”，需要在目标通道实际出声时从对应监听点取音。用 `list_audio_taps` 确认宿主和位置，再按用户授权用 `measure_audio` 或 `listen_audio`。没有信号来源时，说明无法核实当前工程的实际输出。不要因此自行播放、录音、插入插件或保存工程。

### 给 Agent 的操作顺序

三个入口 `--daw-mcp`、`--cubase-mcp`、`--nuendo-mcp` 都提供以下工具。整次试听保持同一条 stdio 连接，不传 host。

1. 用 `render_sources` 传 source，填本机已保存的 CPR、NPR、WAV、AIFF 或 FLAC 绝对路径。读取 source_sha256，在 items 核对名字、类型和 track_id。重名先确认，列表支持 offset 和 limit。单个音频文件的 track_id 为 audio。
2. 后续固定传 source、source_sha256、track_id。用 `render_chain` 检查插件名、slot、cid。chain 取 dry 时保留乐器，跳过已存插入。取 saved 时包含能还原的推子前串联立体声 VST3。音源为 -1，已存插槽从 0 起。若要模拟另加效果，在 effects 传对象数组，每项含本机已确认的 cid，可选本机 .vstpreset 的绝对路径 preset，最多四项，从 100 号槽起。QQ Daddy 监听插件无需参与。只使用 Steinberg 本机插件缓存能唯一对应的类。
3. 在相同链上调用 `render_parameters`，加 slot 和可选的 query，例如 Color。只使用本次返回的原生 id 和完整 name，跳过 read_only。宿主实时接口的编号不能照搬。插件实例可能需要几十秒加载。
4. 用 `render_segment` 传 start 和 seconds，单位为工程起点或文件起点后的秒数。长度 0.05 到 30 秒，默认提前 1 秒准备音源和效果器，preroll 可设 0 到 10 秒。保留返回的 handle 作为 A。B 沿用同一时间、源文件和准备时长，按用户意图添加 effects 或 changes。每项 changes 必须同时传 slot、cid、id、name、value，value 是 0 到 1 的归一化值。改动只作用于这次预听，原工程和当前宿主均保持原样。
5. 用 `compare_renders` 传 before 和 after 两个 handle，看原始浮点信号的电平和差分。可用 `listen_render` 传 handle、offset、seconds 取回其中最多 4 秒的立体声 WAV，offset 相对于片段开头。超出满刻度时试听编码会衰减，参考 encoding_gain。只看指标时不要传音频给模型。检查 silent 和 warnings，静音不能证明插件没有影响。不同采样轮替也会产生差异，必要时重复一次未改参数的对照。
6. 在清理步骤中对所有 handle 调用 `release_render`，包括部分失败的情况。最后一次听取也可带 release=true。用 `render_status` 确认缓存。每个服务进程最多保留 4 段，每段创建 180 秒后自动清理，连接退出时进程释放内存。QQ Daddy 不保存试听音频文件。已经返回给客户端的音频由客户端管理，清理缓存不能撤回。

例如给同一段音频的预听副本加一个效果，先按实际路径查询，再将下面字段换成回读结果。A 省略 effects 和 changes，B 使用下面的请求体。参数名和数值只说明格式，具体处理由音乐人决定。

```json
{
  "source": "D:/Audio/example.wav",
  "source_sha256": "<render_sources 返回的哈希>",
  "track_id": "audio",
  "start": 12,
  "seconds": 3,
  "effects": [{"cid": "<已安装效果器的 32 位 CID>"}],
  "changes": [{"slot": 100, "cid": "<同一 CID>", "id": 123, "name": "Output Gain", "value": 0.5}]
}
```

**如何说明试听结果**　明确标为“按已保存状态独立渲染的单轨预听”。固定 48 kHz 立体声，音源按时间推进，效果器补偿其报告的固定延迟。此路径不含未保存改动、完整 CC 和自动化、通道推子、编组、发送或母线。乐器按 MIDI 通道 1 发送音符，节拍同步效果按片段准备起点附近的固定速度处理。没有完整复现 ARA、宿主拉伸和复杂剪辑的保证。遇到缺失媒体、侧链或无法加载的插件，说明限制，不能自行跳过后声称听到了真实混音。

## 第三方来源

- [Bitwig MCP](https://github.com/maxdahl/bitwig-mcp/tree/c13fccf3ffd5fd573260088d18676fb896b017c9) 由 Zdeněk Neuman / PX-Audio 等贡献者提供，MIT。此构建将监听范围收窄到本机 IPv4，编译使用 [Gson 2.13.2](https://github.com/google/gson/tree/gson-parent-2.13.2)，Google，Apache 2.0。依赖采用本地可用版本。
- [Ableton MCP](https://github.com/ahujasid/ableton-mcp) 由 Siddharth Ahuja 等贡献者提供，MIT。宿主脚本来自 [PyPI 1.5.0](https://pypi.org/project/ableton-mcp/1.5.0/)，本包将监听地址固定在本机。两项的许可原文随扩展提供。
- [DAWproject 支持清单](https://github.com/bitwig/dawproject#daw-support) 描述文件交换范围。[Steinberg MIDI Remote 版本表](https://steinbergmedia.github.io/midiremote_api_doc/versions/) 描述宿主接口版本。