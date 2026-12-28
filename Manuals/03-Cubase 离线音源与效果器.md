# Cubase / Nuendo 离线音源与效果器

**改已有 CPR / NPR 前先读[第 04 篇「只改授权内容」](04-已有工程离线操作.md#只改授权内容)。** 保存音色或改插槽前，先核对未委托的插槽、自动化、路由和媒体。独立试听只证明该实例的结果。 如有未知差异或缺少必要的宿主重开验证，停止交付。

已有乐器轨要增加 MIDI 片段、向片段中写音符，或要比较工程转换前后的事件数量，请读[第 14 篇 · 已有轨道写 MIDI 与工程自检](14-Cubase%20MIDI%20片段与诊断.md)。`cpr_parts.py` 用合成工程练习，`project_check.py` 只输出汇总报告。 如果有完整参考，见第 14 篇第 5 节。用 `cpr_restore_cc.py` 先做只读检查，分清事件通道与实际输出。 已有部分 CC 或片段切分不同，读第 14 篇第 6 节。用 `cpr_restore_cc.py --demo-merge "多片段练习01"` 自测，`--missing-only` 对应 `mode=missing_only`。先检查，冲突即停，只向新副本补缺。

从模板新建带 CC 的乐器轨、定位已有 Part 或处理同名轨，请先读 [13-Cubase 离线改名与 CC.md](13-Cubase%20离线改名与%20CC.md)。先验证音符和 CC 事件，再独立核对插件是否真的载入及发声。

仅当用户明确要改正在运行的 Cubase 12 时转到 [11-Cubase 12 实时乐器参数.md](11-Cubase%2012%20实时乐器参数.md)。离线 ParamID 与实时映射 index 不能按编号互换。

这份手册帮助 Agent 从空白开始建立 CPR / NPR，或在已保存的工程里定位音源、检查插件、另存修改和试听。默认在后台使用 QQ Daddy CLI，不需要运行 Cubase。只在音乐人要求操作当前窗口时才尝试实时 MCP。音乐人决定用哪个音色、改哪个参数和改到多少。

**Cubase 14 原生 Drum Machine 另有入口。** `MDrumTrackEvent` 使用专门的鼓机状态和采样引用。要新建这种轨道，请按 [第 05 篇](05-Cubase%2014%20Drum%20Machine.md) 操作。普通音源清单中找不到它，无法据此判断宿主缺少鼓机。

## 有工程和空工程走两条路径

**手上有 CPR / NPR。** 从 [04-已有工程离线操作.md](04-已有工程离线操作.md) 的只读盘点开始。用 `query` 读现有插槽的保存字段，`apply` 只能修改已确认可写的字段。菜单里的空位、插件内部旋钮和自动化并不通用。需要往现有工程加插件或换槽时，先列冲突和无法完成的项。

**想先练习。** 在解压目录运行下面第一条。第二条只适用于已安装并信任 QQ Super Compression 的机器，另建一份带效果器引用的示例。

```text
python saved_cpr.py --demo --out "练习01"
python saved_cpr.py --demo --with-compressor --out "练习02"
```

脚本生成单声道与立体声 WAV，两条同名 Take、静音的 Bus Print、停用事件、源偏移和淡入淡出。它从素材定位立体声那条，把通道推子从 0 dB 改为 −6 dB，生成 `Edited.cpr`，重新读取各声道并核对原文件指纹。查看 `verified.json` 和 `inventory-*.json`。保留同目录的 WAV。这里的文件夹只管理层级，Bus Print 也是音频轨。两级编组、曲线、禁用轨和首格冲突另由 `python routing_lab.py` 做模拟演练，见第 04 篇。不要把这部分写成真实工程的路由或槽位变动。

**想听效果。** 按第 04 篇用 `preview_cpr.py` 取 8 秒。压缩器的 Output Gain 覆盖只影响内存试听，重新读取工程不会得到这个临时值。写入工程、插件状态可重载、声音变化和宿主打开分别验收。

## 第一次做，先跑通一条轨

解压整个 ZIP，用 Python 3.10 以上版本在解压目录运行。Mac 通常将 `python` 换成 `python3`。找不到程序或两版同时安装时，在命令末尾加 `--cli "实际安装目录/QQ Daddy CLI.exe"`。CLI 要与 ZIP 版本一致，不能单独搬走 EXE。脚本只依赖 Python 标准库及本机 CLI。

```text
python create_and_verify.py score.json "新建测试.cpr"
python check_instrument.py "新建测试.cpr"
```

第一条生成并重新读取 2 轨 5 音，100 BPM。第二条只读乐器清单。这里应为 `instances: []`，因为示例写的是普通 MIDI 轨。它验证记谱，不需要插件，也不会自己发声。用户明确要带音色时，继续下面的流程。不要把这个示例当作带音源的交付物。

### 已有带音色的工程

```text
python check_instrument.py "已保存的工程.cpr"
python check_instrument.py "已保存的工程.cpr" --track-id track-2 --parameters
python check_instrument.py "已保存的工程.cpr" --track-id track-2 --pitch 74 --channel 1 --wav "单轨试听.wav"
```

1. 从第一次的 `instances` 选择用户指定的实例，替换后面两条中的 `track-2`。检查轨名、插件、CID 和 `unavailable`。CID 区分类，相同插件可有多条轨。只对可信的已装模块执行后两步。脚本不会启动 DAW。
2. 第二条单独加载已存状态，列前 10 个公开参数。完整分页见下文。第三条可独立运行，音高和通道按实际音区与分槽替换。此例预热 3 秒，输出 3 秒。长音、乐句和表情曲线按下一节执行。省略 `--wav` 只返回指标。WAV 必须是新文件。先看 `ok`、`stage`、`metrics.silent`、`near_silent`、`overs` 和 `warnings`。若有导出，核听音符起音及尾音。`ok` 只代表本次请求通过。
3. 写入前后各跑一次，使用同一 MIDI、音区、通道、预热与长度，分别写到不同文件。比较响应、波形和可听差异。随机采样、轮替和动态效果可能令两次不同，不能凭波形或音量证明音色身份。这里仅验证独立乐器，未经过轨道插入、发送或母线。

### 长音、弦乐和 CC 试听

**先按整句话选时长。** 3 秒只用于上面的短音示例。算出最早的起音、最后的松键和需要保留的尾音。一次发出完整请求，同一实例走到结尾。不要把长音按固定秒数拆开重触，也不要靠拼接多次启动的片段交付。

1. 已有保存的 CPR/NPR 乐器轨，先运行 `python check_instrument.py "工程.cpr"` 取 track_id。再用下面第一条命令试听当前轨里的普通 MIDI 音符和 CC。时间从工程起点算，单位是秒。用真实的轨号、选区和新文件名替换示例。
2. 只试单音和自画的控制曲线时用第二条。cc.json 是 UTF-8 数组，点格式见下方。跟随所选 MIDI 通道，也可逐点指定 1 到 16。CC 编号 0 到 119，值 0 到 127。按需要给足实际节点。相邻两点之间没有自动补画。避免同采样位置写两个相冲突的值。
3. 需要多音或自定力度时直接使用 `--project-api` 的 `instrument.audition`。从 `instrument.list` 复制 source_sha256、track_id 和 cid，补上 source 与 seconds。再二选一，传 `from_track:true` 和 `track_start`，或传 `notes` 和可选的 `cc`、`bpm`。每条音符含 pitch、velocity、start、duration，可选 channel。时间相对于输出开头。两种输入不要混传。destination 要用新的本地 WAV，省略时 CLI 仅返回检查结果。

```text
python check_instrument.py "工程.cpr" --track-id track-2 --from-track --track-start 10 --seconds 40 --preroll 3 --wav "整句.wav"
python check_instrument.py "工程.cpr" --track-id track-2 --pitch 60 --channel 1 --duration 8 --seconds 11 --cc-json "cc.json" --wav "长音.wav"
```

```json
[{"time":0,"controller":1,"value":56},{"time":0,"controller":11,"value":95},{"time":3.5,"controller":1,"value":80},{"time":6,"controller":11,"value":70}]
```

**怎样判定结果**

- 检查 `continuous_instance`、`frames`、`notes_sent`、`cc_by_controller`、告警和实际音频。时间范围内的事件按速度图换算。遇到跨左边界的长音会提前从起音重放，输出仍从指定位置开始。检查截取点以前的踏板、切奏法按键、通道覆盖、弯音和 DAW 自动化。插件自身的节拍同步只取选区起始速度。此处不带轨道插入、发送或总线。
- 小节之间只想换一个听的位置时，直接读取 WAV 的不同段落。MCP 的 `listen_render` 每次最多返回 4 秒，移动同一 handle 的 offset 即可，听完 `release_render`。每个内存句柄上限 256 MiB，保留 180 秒。长句优先 CLI，按块写 WAV。48 kHz 双声道 16 位 WAV 单次支持 0.05 到 22369 秒，最多 10 万个音符、25 万个 CC 点。预热 0 到 10 秒，采样音源需要等加载和播放完成，客户端超时应留足余量。
- 按音源手册确认演奏法、通道、音域和 CC 用途。Kontakt 内不同库可能响应不同。无公开 VST3 映射会报错。已送达也要做同范围有无控制的 A/B，先独听，检查起音、持续段和松键。保持音时过早静音，先检查原始 MIDI、力度、控制值、采样加载及同一状态在宿主的结果。参考伴奏有原弦乐时单独对齐，避免重叠误判。不要凭波形断定采样流故障。

### 从零做一条带音色的乐器轨

先在用户有权使用的 CPR / NPR 上查 `track_tree` 和 `instrument.list`。选择**名称唯一、音色已保存**的乐器轨。只读原模板，将下面的模板路径、精确轨名和全新目标路径换成实际值。先试一轨一音，通过后再展开整首。

```json
{
  "op":"create_project","destination":"D:/Music/New-01.cpr","bpm":90,"meter":[4,4],
  "tracks":[{"type":"instrument","name":"Strings A",
    "template_project":"D:/Music/Template.cpr","template_track":"Strings",
    "notes":[{"pitch":74,"velocity":82,"start":0.1,"duration":1.8}]}]
}
```

存成 UTF-8 的 `job.json`。Windows PowerShell 用 `& "实际安装目录/QQ Daddy CLI.exe" --project-api .\job.json`。Mac 用 `"/Applications/QQ Daddy.app/Contents/MacOS/QQ Daddy CLI" --project-api ./job.json`。也可把单个 UTF-8 JSON 送到 `--project-api -` 的标准输入。解析退出码和 JSON 的 `error`。以下每项都是单独的 `op`。

检查 `result.verified`，在新文件上 `query` 查 `kind=note` 和 `tempo`，再列音源并试听。`create_project` 的音符时间用秒，`score.json` 用四分音符拍数，`query` 中 tick 按工程返回的 ppq 换算。变速工程应按速度图分段换算。新工程生成后重新取 ID 和指纹。仅有插件路径或预置时，不要捏造模板或静默换音源。可以先验预置，说明缺少可用乐器轨模板，再与用户确认替代交付。

## 加载新音色和写参数

| 要做什么 | 发给 CLI 的 op 和必要检查 |
|---|---|
| 找音源 | `instrument.help` 确认版本和字段。`instrument.discover` 按 query、vendor、cid 等过滤。`instrument.probe` 传 cid 验证能否实例化。扫描记录、实际可加载、拥有所需音色库分别核对。 |
| 找音色 | `instrument.presets` 传 cid、query，必要时 exact、library、category、origin、directory。翻完分页，比较 file_name、internal_name 和库，保留完整 preset_id。重名时不要自动挑第一项。 |
| 载入 | `instrument.load` 传 preset_id、新 destination。可先保存新的 .vstpreset。要替换工程中同类实例，按 help 带 target、target_track_id、target_sha256 和新工程路径。检查 verified、identity_check、内部名称及新轨绑定。没有公开程序列表或适配器的厂商私有库，只能报告已经查到的范围。 |
| 读旋钮 | `instrument.parameters` 传 source、track_id。用 name 和 exact 定位，必要时 all=true，按 next_offset 翻页。非自动化、隐藏或只读项不保证可写。保存本次返回的 source_sha256、instance.cid 以及行里的 id、name、unit、value、display、writable。 |
| 写到新副本 | `instrument.set` 携带 source、track_id、source_sha256、cid 和新 destination。changes 每项的 id、name、unit、before 从本次行复制，before 取 value。新 value 是用户要求对应的 0 到 1 归一化值。不要把面板显示数字直接当 value。程序选择走 instrument.load。 |
| 验收 | 核对 verified、changes 的 readback 和 destination_sha256。对 destination 重新列实例、读取参数、确认显示值，再试听。换音色后重新枚举，不能沿用上个音色的编号。`instrument.audition` 的 changes 只影响试听。 |

已有文件的最小调用可参照 `check_instrument.py`，选预置、改旋钮并比较两份结果参照 `audition_instrument.py --help`。工程查询的 t2、实例 track-2、VST3 ParamID、MIDI CC、自动化 lane 和实时 tag/槽号分别取自对应接口，不能互换。

## 看到报错，从哪一步继续

| 现象 | 已遇到的原因及下一步 |
|---|---|
| `Unknown field(s)` 或 `Unmeasured native instrument class version` | 新建轨道不能直接填 plugin / plugin_path。先查模板轨的原生结构。换一个已保存、已验证的同类模板，先建一轨。保留已写好的音符数据。 |
| `Template uses an unsupported MIDI input or device trailer` | Cubase 原厂管弦模板曾使用另一种 All MIDI Inputs 记录。它影响乐器轨复制。请勿改原厂模板或手改二进制。Windows 1.5.4 已实测直接使用 Cubase Artist 14 的 Symphonic Orchestra.cpr 创建四条 HALion Sonic 乐器轨。其他未知结构仍需另选兼容模板。 |
| `Found: []` 或 `does not contain the preset class ID` | 先查实际保存的 CID、插件代次和本机记录。参数请求可显式传对应的已装 plugin_path。找不到相同类就停止，不猜路径、不改 CID。Kontakt 乐器库名不能代替 Kontakt 模块名。MIDI 端口无法修复离线类不匹配。 |
| Kontakt 参数不见了，或采样器返回静音 | 检查乐器库、授权、已存分槽、MIDI 通道和发声音域，单独试一个音。按需增加 preroll，最长 10 秒。QQ Daddy 对采样器按实时速度推进离线处理并服务加载消息，不开声卡。私有界面参数未向宿主公开时不要编造 ParamID。 |
| FM8 当场变了，重开却恢复 | 曾出现控制器显示新值，处理器尚未保存的情况。QQ Daddy 发送参数后让处理器运行有限的空块，再抓取状态，用新实例重开核验。单纯等待或只读屏幕不足以证明写入。核验不通过保留原件，停止交付该修改。 |
| HALion Sonic 报 `3221226505` / `0xC0000409` | 该码本身不能定位。在 Windows 的 HALion Sonic 7.1.40 曾实测有声后在 unload 异常退出。用脚本保留 stage 和完整错误。若最后是 unload，保留已验的工程，单独报告试听失败。勿从失败进程截取音频冒充成功。Windows 1.5.4 在停止处理后先恢复独立实例的初始音源状态再卸载。用同一音符重复载入，确认进程正常退出且有声。 |
| 写入时指纹或旧值变化 | 重新读取用户最新保存的文件，重新定位轨道与参数。不要覆盖原件或反复发送同一写请求。若用户仍在 DAW 编辑，明确标出所用保存版本。 |

## 插入效果器及链路

**新建工程时加效果器**　用 `create_project` 时，音频轨或单输出且插槽为空的兼容乐器模板轨可填 `inserts`。只使用已核实的本机效果器类。以下请求中的本地 WAV 和输出路径需自行替换。这个示例需要装有对应 CID 的 QQ Super Compression。

```json
{
  "op":"create_project","destination":"D:/Music/FX-01.cpr","bpm":100,"meter":[4,4],
  "tracks":[{"type":"audio","name":"FX Test","events":[{"path":"D:/Music/Input.wav","start":0}],
    "inserts":[{"name":"QQ Super Compression","cid":"ABCDEF019182FAEB51696E6751736370"}]}]
}
```

按需在插入对象加 `preset` 指向相同 CID 的 .vstpreset 绝对路径。省略时使用默认状态。可写至多 14 个推子前插入，不会覆盖模板已存在的链。核对 result.tracks 中的 inserts，再按下列步骤检查。此方法只用于新建工程，不能给任意已存在轨道直接装插件。

1. 用 `query` 指定 source、track、`kind="channel"`、`parameter="InsertFolder"`，查目标槽、整排 Bypass、该槽 Active 和完整字段路径。只改明确标记为 writable 的字段。按主指南“枚举 Insert”绑定 id、parameter 和原值，另存后复查。`instrument.set` 不适用于效果器。不要承诺能向现有 CPR 的任意空槽装任意 VST3。
2. 查插件自动化先查 `automation_lane`，再按目标、连接和 lane_id 查 `automation`，核对点的位置和原值。静态推子、片段增益、CC、插件旋钮和自动化点不能互代。字段映射未经验证时只报告，不猜数值。
3. **需要比较已存插入链时**，可选 `--daw-mcp` 的离线渲染工具，不需要连接 Cubase。`render_sources` → `render_chain` → `render_parameters` → `render_segment`。固定文件指纹、track_id、起点和时长，先 dry，再 saved。用 `compare_renders` 和 `listen_render` 对照，在 finally 中 `release_render` 释放全部句柄。预听期间的 changes 不会写回工程。这个流程已用压缩器的输出增益做过对照。对侧链、多输出、总线、自动化和未保存改动不作完整还原承诺。
4. 若独奏能响、链路却失败，从 dry 开始逐步缩小到插件和槽位。保留失败信息，区分插件缺失、状态不兼容、延迟改变和静音。不能把跳过插件的结果称作原混音。需要确证当前工程实际声音时才走已配置的监听点。

**单声道插入或音量包络报错时**，先看 [第 04 篇第 3.1 节](04-已有工程离线操作.md)。先查实际的输入、输出和包络位置，再用 `preview_cpr.py --compare-layouts` 固定同一份素材做对照。只读参数成功不代表插件接受这个声道布局。不要把离线预听值当成宿主调音台结果。

## 三种容易混在一起的验证

- FM8 的 .nfm8 适配器同时核对音色内容和内部名称。修改后再打开，确认对应 ParamID 读回新值。
- Synplant 的公开程序用程序库、序号、名称和重开后的选择值核对。名称搜索命中还不能说明已载入。
- QQ Super Compression 对同一素材做两次隔离试听，只有试改的输出增益不同。电平差证明试听链生效，重新读回原件指纹不变，说明此次试改没有写回。不要把示例数值套用到音乐人的工程。

## 从实际工程中保留下来的复查办法

- **从交付文件取证。** 改过某个 Kontakt 乐器的公开参数后，关闭本次独立实例，改用新 CPR 的绝对路径。先重新查轨名和 CID，再取该轨的参数 ID 与显示值。用新文件中的状态试听。只读刚才编辑过的内存或外置预置，会漏掉工程没有保存修改的问题。
- **把谱面问题和发声问题分开。** 对照同轨的原文件和副本，先按音高、起点、时长、力度和通道读回 MIDI，再从新文件提取音源状态做单轨检查。只改一个旋钮时还要确认 MIDI 没有被改动。多轨用相同的时间零点，记录变速点附近的拍位与秒数。按速度图逐段换算，勿把整曲当作同一速度。单段试听只用一个 BPM，不足以验证整曲变速。
- **多个效果器要分层检查。** 先确认源音频，在目标轨上核对插件顺序、各槽启用状态、整排旁通及已保存状态。再比较相同区间的干声和处理后信号。机架内部的插件需要在机架里查，不能将顶层插槽序号当作机架内编号。离线合听和宿主实际播放应分开标注。

## 给音乐人的回报

分别列出生成路径、文件回读、音源身份、参数重开、试听是否有声、目标 DAW 是否实际打开。未测的项目写“未测”。故障记录只包含版本、系统、插件版本与 CID、失败阶段、错误原文和最短复现步骤。外发前隐去私人路径和曲名，无须提供真实歌曲、音色库或插件二进制。
