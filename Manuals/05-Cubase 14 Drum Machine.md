# 用单击 WAV 和 MIDI 新建 Cubase 14 原生 Drum Machine 工程

**改已有 CPR / NPR 前先读[第 04 篇「只改授权内容」](04-已有工程离线操作.md#只改授权内容)。** 往已有工程写鼓机状态时，保留其他打击垫、采样引用和无关轨道。 如有未知差异或缺少必要的宿主重开验证，停止交付。

这篇指南供 Agent 在 Windows 或 macOS 后台把音乐人提供的单击采样和鼓点写进一份新的 CPR。目标是让对方在 Cubase 里看到原生鼓机、可编辑的 MIDI 片段和一条默认静音的备用音频轨。请把选音、节奏、力度和效果处理留给音乐人决定。

**先确认任务。** 只需普通 MIDI 轨就走主指南的 `create_and_verify.py`。需要可触发的原生鼓垫才用本篇。只允许新建独立工程，不往已有 CPR 塞轨道。要并入已有工程时，先交付独立文件，说明还需要在宿主里核对和导入。

| 任务 | 需要什么 | 能核对到哪一步 |
|---|---|---|
| 试 16 个鼓垫，或用自己的 WAV 和 JSON 音符 | Windows 或 macOS、Python 3.10+、解压后的整份 ZIP | 文件写入、重新读取、独立试听 |
| 从已有 .mid 读取鼓点 | 再加同版 QQ Daddy CLI，只调用 `summary` 和 `query` | 单条鼓轨、一个通道、键位映射、起点、力度和时长 |
| 看实际波形、听鼓机、保存后重开 | 安装了原生 Drum Machine 的 Cubase，另行在测试副本验证 | 需要宿主实测，独立 WAV 不能替代 |

完整版和 Lite 可使用同一练习。`drum_machine14.py` 是 ZIP 内的实验脚本，配套 `drum_machine14.layout.gz` 存放脱敏的单垫结构。没有新增 `--project-api` 操作或实时 MCP 工具。不需要打开 DAW、安装虚拟 MIDI 端口、给插件做 MIDI Learn 或下载别人的采样。

## 1　第一次使用，先跑 16 垫短测

解压到可写的本地目录。在包含 `00-先读我.md` 的目录打开 PowerShell，依次运行两条命令。若输出目录已存在，改用新名字。每次重新生成都用新目录。

```powershell
python drum_machine14.py demo --out DrumDemo
python drum_machine14.py verify DrumDemo
```

预期收到 `pads=16`、`notes=16`、`status=file_check_only`、`host_open_verified=false`。练习按 120 BPM、4/4，在一小节内依次敲 MIDI 36 到 51 各一次。用的是 16 个长度和频率不同的合成测试音，目的是让错键、静音和截断容易被发现。

| 输出 | 用途 |
|---|---|
| `DrumDemo/Drum Machine.cpr` | 一条原生鼓机轨，一条默认静音的独立试听轨 |
| `DrumDemo/Audio/` | 每垫一份 WAV 的副本，另有 `QQ Drum Print.wav` |
| `DrumDemo/kit.json` | 可查看键位和音符。要改编时复制一份，保留文件的相对路径关系 |
| `DrumDemo/verified.json` | 通过文件核对后才生成。列出各垫键位、采样文件、帧数、触发次数、标识和 SHA-256 |

**交付整个目录。** 只发 CPR 会缺采样。建议直接在最终本地位置创建。组件内部包含绝对路径，跨机或移动后可能需要重新链接。可把目录完整移到对方电脑后，在新位置用 `build` 读取原 `kit.json`，输出到另一个新目录以重建路径。只在最初生成的文件上用 `verify`。它会按生成时的布局和文件元数据严格复核，移动、重存、改采样或时间戳变化都可能造成差异。不要覆盖用户修改。

## 2　换成音乐人自己的 WAV

在自己的目录中准备 `Kick.wav`、`Snare.wav` 和下列 `kit.json`。路径相对这份 JSON 解析，也可以用本机绝对路径。示例数字只用于验证。

```json
{
  "bpm": 120,
  "bars": 1,
  "pads": [
    {"key": 36, "file": "Kick.wav"},
    {"key": 38, "file": "Snare.wav"}
  ],
  "notes": [[0, 36, 90, 120], [480, 38, 84, 60]]
}
```

```powershell
python drum_machine14.py build "D:/Music/Kit/kit.json" --out "D:/Music/Kit-01"
python drum_machine14.py verify "D:/Music/Kit-01"
```

- 一个音符为 `[起点 tick, MIDI 键号, 力度, 时长 tick]`。每拍 480 tick，每小节 1920 tick。校验以 MIDI 数字为准，本例 36 对应 Cubase 的 C1。力度为 1 到 127。时长必须大于零，结束不能超过循环终点。One-Shot 的实际尾音要在宿主中试听。
- 当前模板要求 MIDI 36 有采样，总共 1 至 16 个不同键位，范围 36 至 51，可跳号。允许已装采样但没有击打的对照垫。不要替音乐人自动交换键位。
- 只接受普通 RIFF WAV，48 kHz、立体声、24 位整数 PCM、44 字节头、无附加块。单个样本不超过 30 秒。其他格式请从原件另存兼容副本，保留原文件。请勿改扩展名冒充转换。
- 只做一台鼓机、固定速度 20 至 300 BPM、4/4、1 至 32 个整小节，循环最多 30 秒、1 至 4096 次触发。长尾叠加量过大时拆成短段。使用短路径，中文和空格可用。鼓垫名来自输出文件名，会加上键号，便于对照。

## 3　直接用 .mid，一次看懂重映射

先完成第 1 节并保留 `DrumDemo`。下面用 ZIP 自带的 `drum-hits.mid` 和 `drum-map.json`。这两份只用于练习。

```powershell
python drum_machine14.py build drum-map.json --midi drum-hits.mid --out DrumMidi
python drum_machine14.py verify DrumMidi
```

预期两垫、16 个音符，每垫 8 次。源键 36 不变，64 改由 38 触发。`key` 是目标键，`from_key` 是原文件键，省略时沿用目标键。输出 `kit.json` 已保存重映射后的音符。启动目录或模板名称变化时，需修改 `drum-map.json` 中的 WAV 路径。找不到 CLI 时请在 `build` 命令末尾追加 `--cli "实际目录/QQ Daddy CLI.exe"`。同版 CLI 需保留配套的 `_internal`。

换成自己的 MIDI 时，地图里保留 `"notes": []`，明确填写 `bpm` 和 `bars`。只导入单轨单通道音符。允许 SMF 0 / 1 和独立的速度信息轨，原有节拍需与地图一致。输入 PPQ 的起止位置必须能无损换算到 480。脚本会分页读取并复核来源指纹。同音重叠配对不清、漏配键、速度不匹配、多通道或包含不支持的控制事件时先停下。只导出需要的鼓轨片段另试，保留原 MIDI。文字、轨名、其他演奏控制和宿主效果不会写入鼓机，输出音符走通道 1。

## 4　怎样判断有没有成功

1. 先看退出码，再看 `verified.json`。报错时保留错误文本和不完整目录，下次换一个新目录。不要只根据出现了 CPR 文件就交付。
2. 确认鼓垫数、MIDI 总数、每个键的触发数和 WAV 指纹。输入的起点、时长和力度应逐个保留，允许明确要求的音高映射。没有触发的已装垫会显示零。
3. 先在后台读 `Audio/QQ Drum Print.wav`，它用相同的 WAV 和音符单独合成，力度权重为 `(velocity/127)²`，跨界尾音折回开头，过载时降低整体增益。`preview_scale` 记录缩放值。这个试听可查节奏、素材和明显静音，无法验证宿主中的复音、力度响应、实际路由和插件效果。若使用处理过的 WAV，避免对同一声音再重复加效果。
4. 只有得到用户授权且宿主空闲时，才另开测试副本。检查是否缺文件、鼓垫名和波形、主输出。逐个触发 36 到 51，检查根音、末尾、连续击打和循环点。单听备用轨时先静音鼓机，避免叠加。由 Agent 打开的测试工程验证后要关闭，保留用户的其他窗口。
5. 宿主另存后用语义核对。运行时 ID 或字段排序可能变化。分别记录磁盘回读、独立试听、Cubase 重开、实际发声和宿主重存结果。没做的项目写「待实测」。

## 5　给维护者的格式核对表

本例依据 Windows 上的 Cubase 14.0.41.374 和 Drum Machine 1.0.20 单垫模板。初始模板曾在宿主界面保存。脚本使用内置的脱敏结构，后续创建在后台完成。Windows、Apple 芯片 Mac 和 Intel Mac 均需核对写入位置与回读结果。文件验证不代表 Cubase 已经加载了所有鼓垫。其他宿主版本、多个实例、任意已有工程和不同归档宽度仍未验证。

| 层次 | 写入和回读重点 |
|---|---|
| 轨道和设备 | `RIF2` 大端、宽度 8。事件为 `MDrumTrackEvent`，设备为 `MInstrumentTrack`、Type 21、`DrumChannel`。保留 `All MIDI Inputs` 尾部和类型声明。常规乐器模板校验不适用于该轨 |
| 端口和输出 | CID 为 `596A0C40E8D8BD428A8C8E25CBCB56F2`。本例单实例后缀 `-0`。虚拟端口 ID 为 `O\|实例ID\|Input 1`。两处 OutputBusValue 指向本模板的主输出。其他工程不能照抄总线号和实例号 |
| 两块状态 | `audioComponent` 和 `editController` 的 zlib 流从 16 和 20 字节开始。紧挨各流起点之前的 4 字节记录小端压缩长度。属性树解码后先重新编码并逐字节对照。未知类型停止 |
| 鼓垫与音区 | `bank/programs/0/sublayers` 共有 128 槽。保留目标槽顶层标识，重新分配子对象与音区标识。同步名字、快速控制和 `layerPadPosition_N`。`zdata` 按小端标签与含头总长读取。根音、触发范围、One-Shot、帧数与末帧索引分别核对 |
| 文件描述 | `0x000A0065` 记录文件长度、帧数、数据偏移和 UTF-16LE 文件名。`0x000A0001` 为带终止符的绝对路径。`0x000A000B` 用帧数减一。`0x00340005` 和 `0x0034000D`在此样本中沿用键号加一，时间字段也来自样本拟合，其他格式需重新验证 |
| 三处媒体 | 组件音区、编辑器 `ProductSettings/ProjectStore` 和工程 `ProjectStore/ProjectPlugInfo` 一一对应。编辑器用 StorageUID 关联正斜杠 UTF-8 路径。检查 FNPath、AssetOID、两份 UID 列表、FrameCount、Length。对象声明子类型 20，FPath 和 Stream 引用子类型 21。不要靠搜索和替换二进制文本改路径 |
| 媒体池与片段 | 每垫一份文件，另有一份试听。重新计算对象长度和引用。`MMidiPartEvent` 包含 `MMidiPart`。用坐标、速度、拍号和实际音符逐项核对。独立插件扫描器能看到类名也不代表能在宿主外实例化 |

建议回归时先试单垫、两个长度不同的垫，再试一页 16 垫。至少覆盖错误 StorageUID、错连 Stream、缺失编辑器路径和错配音区四种错误。若手头只有一条混好的鼓声 WAV，不要把它当作已分好的单击素材或已识别的 MIDI。
