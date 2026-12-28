# QQ Daddy 1.5.6 · Agent 编辑工程

**改已有 CPR / NPR 前先读[第 04 篇「只改授权内容」](04-已有工程离线操作.md#只改授权内容)。** 已有工程只改明确授权的内容。由 Agent 核验未改部分，原件只读，另存副本。 如有未知差异或缺少必要的宿主重开验证，停止交付。

已有 .als 或要转入 Live 时先读[第 18 篇 · Live 编排离线处理](18-Ableton%20Live%20编排离线处理.md)。不要求启用实时控制。


涉及 RPP 双向迁徙、Logic 配速、SONG 模板音频或 Studio One / Fender Studio Pro 实时操作，先读 [第 17 篇 · 工程迁徙与实时控制](17-工程迁徙与实时控制.md)。已保存的文件优先走 CLI。只有用户明确要求控制正在运行的宿主时，才检查专用 MIDI 端口和控制器。

REAPER 存档导出 WAV 和 Cubase Pattern 位置检查，详见 [第 16 篇](16-REAPER%20渲染与%20Cubase%20Pattern.md)。

### Pro Tools 12.5 · 离线 PTX 试读与音频 AAF

ACEP 或 WAV 可生成内嵌 AAF。反向可直接读取 Pro Tools 12 的 PTX 音频剪辑，也可选导出的音频 AAF。先调 ptx_inspect，核对 ptx.skipped、采样率和时间位置。PTX 转 ACE 保留受支持的淡入淡出、推子、声像、剪辑增益和场景标记。音量变化写入新 WAV。其他格式将可识别的淡化、增益和静态声像写进媒体。AAX 插件跳过。使用 transfer_formats、transfer_inspect 和 transfer_project，详见 Agent 指南的 Pro Tools 章节。Pro Tools 无实时控制。用 transfer_project 传 format 为 ptx 从可用音频新建 PTX，保留 Project.ptx 和 Audio Files。工程模板为 2024.10.2，未验证 12.5 打开。已有 PTX 只读。文件已回读，待宿主实测。

Agent 可以从磁盘读取工程，查询现有对象、修改指定字段并写出一份可以回读的工程副本。用户可以把修改后的副本放回对应的 DAW 继续编辑。下面只列本版新增接口的覆盖范围。

| 用户交来的文件 | Agent 可以改什么 | 已核对的样例 |
| --- | --- | --- |
| DAWproject 1.0 · `.dawproject` | 已有轨道名、静态速度、通道音量／声像／静音、片段起点和长度、音符音高／力度／时值、标记和支持的自动化点值。可查询插件标识和媒体引用 | Bitwig Studio 5.0 官方示例的工程 XML。音高从 65 改成 66 后通过官方 XSD 校验。测试归档中的媒体、插件状态等其他成员逐字节一致 |
| Ableton Live · .als | 已保存的 Ableton Live 编排可离线改轨名、推子、声像、音符、标记和音频片段，重连素材，试听单条音频轨最多 30 秒。转入 .als 需 Live 保存的固定速度 4/4 模板，每轨一个未循环的独立占位片段，音频关闭 Warp。请连同 Samples 交付。试听含片段增益与线性淡化，未含设备、发送和轨道混音。Warp 采用变速重采样。Session 和 Groove 不计入编排。文件级验证，需在 Live 打开核对。 | Live 12.3.6 文件范围和合成编排回读 |
| FL Studio · `.flp` | fl_create 创建 20.8.4 基础工程，transfer_project 支持 FLP 双向迁徙。配套 WAV 请一并保留。可修改 Pattern 内音符的起点、时值、音高、力度、声像、微调音高和释放值 | FL Studio 20.8.4 多通道 Pattern，音高 60 → 58，工程只变化一个字节 |
| REAPER · `.rpp` | 详见第 16 篇 C、D。新建、轨道和片段、音符、CC、弯音、简单自动化、插槽旁通。reaper.fx 和渲染另需本机 REAPER | Windows 7.86 合成工程另存重开，独立插件改参和同段渲染，Mac 待验 |
| LMMS · `.mmp`、`.mmpz` | 轨道名称、静音和独奏，Pattern 起点，音符音高、起点、力度、声像和正时值等现有字段 | 官方多轨示例，压缩工程改音符力度，未压缩工程改含中文、引号与 & 的轨道名 |
| Ardour · `.ardour` | 播放列表里的 Region 名称、普通 Location 标记名称。可读样例中保存的位置和长度 | Ardour 官方单 Region 工程，以中文重命名后回读 |

以上验证在文件层完成。安装版本、插件可用性和各宿主对交换字段的实现会影响打开后的结果。格式概念包括多个层次。直接交来 Live 的 ALS 或 FL Studio 的 FLP，可以编辑该原生文件。交来 Studio One 或 Bitwig 导出的 DAWproject，编辑结果是新的 DAWproject，回到宿主后可继续另存为其原生工程。QQ Daddy 1.4.39 尚未验证直接编辑 Studio One 的 SONG、Bitwig 的 BWPROJECT、Logic 的 LOGICX 或 Pro Tools 的 PTX。

## 让 Agent 调用

Windows 入口是同目录下的 `QQ Daddy CLI.exe`。使用参数 `--project-api -` 从标准输入收发 UTF-8 JSON，或使用 `--project-api 请求文件.json`。调用时无需打开 QQ Daddy 窗口或 DAW。可从 QQ Daddy 源码使用同样的参数运行 `App/qq_ai_daddy.py`。

1. 发送 `{"op":"summary","source":"D:/Music/Example.dawproject"}`，获取文件指纹 `source_sha256` 和对象数。
2. 发送 `{"op":"query","source":"D:/Music/Example.dawproject","kind":"note","limit":20}`。使用返回对象的 `id`、`values` 和 `writable`；翻页继续传 `offset`。不同格式保留各自的字段名和单位。如需按轨道筛选，可使用返回的 `track`。
3. 发送下方的 `apply` 请求。把示例中的指纹、ID 和旧值换成查询得到的实际值。输出使用未占用的同后缀路径，推荐和原工程放在一起，以便相对路径指向原音频。

```json
{
  "op": "apply",
  "source": "D:/Music/Example.dawproject",
  "destination": "D:/Music/Example-edit.dawproject",
  "source_sha256": "替换为 summary 返回的指纹",
  "changes": [
    {"id": "替换为 query 返回的音符 ID", "parameter": "key", "expect": 65, "value": 66}
  ]
}
```

写出前会检查原值和源文件指纹，写出后重新打开并核对改动。遇到旧值变化、同一字段重复修改或目标文件已存在时会报错。文件引用保持现有路径，DAWproject 内已嵌入的文件随新归档一同保存。这个接口处理已有对象的字段，没有提供跨格式导出、增删音轨或任意改写第三方插件内部状态。单份未压缩工程描述最大为 256 MiB，DAWproject 内嵌的音频、视频和插件资料按流复制，另行计量。

音符起点保留各宿主的时间语义。例如 FL Studio 的 `position_ticks` 相对于 Pattern，`ppq` 表示每个四分音符的 tick 数；DAWproject 的音符和片段可以分别处于不同的时间容器，查看 `timeUnit`。同一音符在编排上可能因为循环或 Pattern 复用而播放多次。

## DAWproject 与其他软件

DAWproject 是 Bitwig 和 PreSonus 发起的免费开放交换格式。官方列出 Bitwig Studio 5.0.9、Studio One 6.5、Cubase 14、Cubasis 3.7.1、VST Live 2.2 和 n-Track Studio 10.2.2。Nuendo 14 也有 Steinberg 官方支持说明。VST Live 可确认的方向是导入，各 DAW 的双向字段覆盖并不相同。[Bitwig 的格式规范和宿主清单](https://github.com/bitwig/dawproject) · [Nuendo 14 公告](https://ocl-steinberg-live.steinberg.net/_storage/asset/584540/storage/master/Press%20Release%20-%202025-03-19%20-%20Nuendo%2014-%20EN.pdf) · [Steinberg 的 Cubasis 交换说明](https://helpcenter.steinberg.de/hc/en-us/articles/25142209226642-DAWproject-Exchange-Cubasis-projects-with-Cubase-and-other-DAWs) · [VST Live 的 DAWproject 导入记录](https://www.vstlive.net/installer/VST_Live_2.1.32_Version_History.pdf)

Jürgen Moßgraber 的 ProjectConverter 是免费的独立转换器，可在 REAPER 的 RPP 和 DAWproject 之间互转。DawVert 的项目维护者另列了自己的输入和输出格式，包括 Ableton Live、FL Studio 和 LMMS。本版 QQ Daddy 通过自己的工程接口编辑上述已列字段。[ProjectConverter](https://mossgrabers.de/Software/ProjectConverter/ProjectConverter.html) · [DawVert 输出格式](https://github.com/DawVert/DawVert/blob/main/docs/output_plugins.md)

公开样例与结构参考来自 [Bitwig](https://github.com/bitwig/dawproject)、[LMMS](https://github.com/LMMS/lmms/tree/master/data/projects)、[Ardour](https://github.com/Ardour/ardour/tree/master/libs/ardour/test)、[REAPER 工程解析器作者](https://github.com/GriffinSauce/reaper-project-parser)、[Ableton 测试工程作者](https://github.com/evanmusial/ableton-live-tools)和 [PyFLP](https://github.com/demberto/PyFLP)。
