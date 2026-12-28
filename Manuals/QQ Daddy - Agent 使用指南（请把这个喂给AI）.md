# QQ Daddy · Agent 使用指南

适用于 QQ Daddy 1.4.46。完整安装包含桌面应用、CLI、谱面编辑器、音频插件及基础分轨资源。Studio One 的 .song 与 Bitwig 的 .bwproject 提供只读试用。请按下面的格式表选择对应入口。

## Agent 如何读取和修改 Kontakt 乐器参数

用户说“看一下这轨 Claire 有哪些旋钮”时，可以直接从已保存的 Cubase 工程（`.cpr`）、Nuendo 工程（`.npr`）或单个 VST3 预置（`.vstpreset`）读取 Kontakt 当前音色公开的参数。用户指定修改时，可以写入一个新副本并回读确认。这个流程无需启动 QQ Daddy 界面、打开 DAW、插入 QQ Daddy 插件，或给旋钮逐个映射 MIDI CC。执行读取的机器需要安装并授权工程实际使用的 Kontakt VST3 和相应音色库。

| 用户的意图 | Agent 应该用哪个入口 |
|---|---|
| 列出某轨当前音色有哪些参数、各是多少 | `instrument.list` 找到目标轨，再用 `instrument.parameters` 查询该实例 |
| 按旋钮名称修改已保存的工程 | 精确匹配离线查询返回的名称，使用该行的 VST3 ParamID 调 `instrument.set`，然后从输出文件回读 |
| 在打开的工程里立即看见变化 | 查询 `instrument.live.parameters`。先在同一实例核实实时槽位与实际旋钮的对应关系，再用 `instrument.live.set`。见下方 Claire 实测 |
| 换了 Kontakt 音色或换成其他 VST3 音源 | 对新的轨道和预置重新枚举。参数名称、编号和可写性都取自本次返回 |

### 从已保存的工程读参数，再按名称修改

每次调用向 CLI 的标准输入发送一个 UTF-8 JSON 对象，读取标准输出中的 JSON。Windows 例如 `"D:\Program Files\QQ Daddy\QQ Daddy CLI.exe" --project-api -`，自定义安装时换成实际路径。macOS 使用 `"/Applications/QQ Daddy.app/Contents/MacOS/QQ Daddy CLI" --project-api -`。发送 `{"op":"instrument.help"}` 可以检查已安装版本提供的操作。

以下请求依次演示“把钢琴轨 Claire 的 Color 改到归一化值 0.25”。路径为示例。先读取工程，再用真实回包替换示例中的标识。

1. **选定实例。** 请求返回 `source_sha256` 和 `instances[]`。用轨道名、`slot_name`、`plugin` 找到用户指的那一轨，取该行的 `track_id` 和 `cid`。工程里有多个 Kontakt 时，仅凭插件名无法确定是哪一架钢琴。

   ```json
   {"op":"instrument.list","source":"D:/Music/配乐.cpr"}
   ```

2. **查看音色参数。** 把下面的 `track-2` 换成上一步返回的轨道 ID。省略 `name` 可列出参数，按 `next_offset` 翻到末页。指定 `name` 是子串搜索，请在结果中精确匹配目标，检查 `id`、`value`、`display`、`unit`、`steps`、`read_only` 和 `hidden`。若名称未找到，可加 `"all":true` 检查插件公开的完整列表；插件没有公开的面板控件无法通过此接口修改。若有多个本地插件模块匹配，可传 `plugin_path` 指定实际的 VST3 模块。

   ```json
   {"op":"instrument.parameters","source":"D:/Music/配乐.cpr","track_id":"track-2","name":"Color"}
   ```

3. **另存用户要求的改动。** 复制返回的工程指纹、插件 CID 及匹配行的数字 `id`。本次测试的 Claire 返回 `Color` 的 ID 为 `0`。写入值范围是 0 到 1；用户说的是毫秒、分贝或档位时，先核对插件的显示值和量程。目标目录须已存在，目标文件须使用新文件名和与源文件相同的扩展名。如果工程在查询后又保存过，请重新枚举并核对参数。

   ```json
   {"op":"instrument.set","source":"D:/Music/配乐.cpr","track_id":"track-2","source_sha256":"替换为本次返回的工程指纹","cid":"替换为目标实例的cid","changes":[{"id":0,"value":0.25}],"destination":"D:/Music/配乐-Claire修订01.cpr"}
   ```

4. **验证并交付。** 检查 `verified` 以及 `changes[]` 中的 `name`、`before`、`requested`、`readback`。再对 **destination** 调用 `instrument.list` 和 `instrument.parameters`，确认新文件里同一轨、同一音色的参数值。告诉音乐人轨道、音色、参数、修改前后数值和可打开的副本路径。只要求查看时，完成第 2 步即可。

### 在打开的 Cubase / Nuendo 工程中实时控制

1. 在宿主中选中目标乐器轨。发送 `{"op":"instrument.live.ports"}` 确认端口。已配置的机器可以直接查询参数。虚拟 MIDI 总线负责传递控制消息，参数反馈来自宿主 MIDI Remote。
2. 发送 `{"op":"instrument.live.parameters","host":"Cubase","offset":0}`。每页检查 8 个位置，按 `next_offset` 翻页，最多覆盖宿主库的前 256 个位置。核对 `track`、`plugin`、`target` 和目标行的 `index`、`name`、`value`。实时 `index` 和离线 VST3 ParamID 属于不同接口，不可相互代填。
3. 需要实时写入时，把本次回包的 `host`、`target`、`index`、`name` 和原值 `before` 传给 `instrument.live.set`，`value` 填目标归一化值。切换轨道、插件或预置后重新查询；无法确认实时槽位对应哪个旋钮时，按名称编辑可走上面的工程副本流程。

**Claire 的已知问题（QQ Daddy 1.4.43）。** 在 Windows 的 Cubase 14.0.41、Kontakt 8、Claire 实例上，实时槽位 0 显示 `Attack`。写入后保存测试工程并从磁盘独立回读，实际改变的是 `Color`（VST3 ParamID 0）。归一化值从 0.75 改为 0.25，再恢复到 0.75，两次都已生效，两次接口却都返回 `Target changed before readback`。遇到该报错或超时，先重新查询轨道、插件和实际数值，确认写入结果后再决定下一步。按名称修改 Claire 的 Attack 时，不能依据这条实时标签写入。这个对应关系仅在该测试实例得到验证。Nuendo 此次已核对端口和脚本，宿主内的实时参数读写尚待验证。

**首次配置端口。** 已有两条专用虚拟总线时，可发送 `{"op":"instrument.live.configure","host":"Cubase","layout":"buses","a":"发送总线全名","b":"返回总线全名"}`，然后重新加载 MIDI Remote 脚本。Nuendo 的 `host` 填 `Nuendo`，两个宿主各用一对端口。

- **本机 Windows** 已为个人非商业用途安装 loopMIDI，登录后自动在后台运行。Cubase 的发送、返回端口分别为 `QQ Daddy CB To DAW`、`QQ Daddy CB From DAW`，Nuendo 分别为 `QQ Daddy NU To DAW`、`QQ Daddy NU From DAW`。其他电脑先枚举实际端口。
- **其他 Windows 配置** 如已提供微软 MIDI Services 控制台，可使用 `{"op":"instrument.live.configure","host":"Cubase","layout":"paired","create_system_pair":true}` 建立专用端口对并安装脚本。旧系统使用适合当前用途的虚拟 MIDI 端口。
- **macOS** 在「音频 MIDI 设置 → MIDI 工作室 → IAC 驱动程序」使设备联机、建立两条总线，再使用 `buses` 请求配置实际端口名。读取已保存工程的参数可以跳过端口配置。

## DAW 开着时，怎样把当前工程交给 Agent

1. **音乐人先保存。** 在 DAW 里保存当前工程，窗口可以继续开着。把这次保存的工程路径交给 Agent。Agent 在后台读取磁盘上的这个版本；保存之后又做的改动，需要再次保存才能读到。本版支持的文件格式见下表。
2. **Agent 另存修改版。** 用户只要求查看时，直接报告读到的内容。用户要求修改时，通常保留原件，另存一个容易区分的新工程。例如，原件叫 `配乐.cpr`，修改版叫 `配乐-钢琴修订-02.cpr`。从新文件回读修改结果，把它的**完整路径**发给音乐人。
3. **音乐人打开新文件试听。** 原来开着的窗口仍然是原工程。用 Agent 给的路径打开修改版，试听并核对所改轨道或段落。满意就从新文件继续工作；不满意就继续用先前保存的原工程。

**可以直接发给 Agent：**

> 我已保存工程，路径是「……」。请在后台读取这次保存的版本，保留原件，把「……」改到一份新命名的工程副本里。请回读确认修改，然后把新工程的完整路径发给我，我会自己打开试听。

## 先判断用户要的是哪种结果

| 用户说 | Agent 的第一步 | 是否需要插件或打开 DAW |
|---|---|---|
| “我保存了，看看钢琴 MIDI 有没有重叠” | 普通 MIDI 轨用 `summary` 和 `query`。若音符改在 QQ Daddy 的 ARA 卷帘里，核对该音频事件保存的谱面修订 | 读已保存的数据可离线进行；不用点「连接当前谱面」 |
| “把这个 ACE 配乐工程移到 Nuendo” | 调 `transfer`，读取生成工程的位置和转换报告 | 主界面和 DAW 均可关闭 |
| “把这段吉他扒出来，放回工程核对” | 确认事件位置和工程速度，用 `transcribe` 生成可编辑谱面，再按 `revision` 修订 | 独立识别可离线；在 Cubase/Nuendo 事件里看卷帘用 QQ Daddy ARA |
| “听听 Kontakt 过压缩后现在是什么声音” | 枚举可用监听点，选定轨道和插槽位置，在宿主播放时取短音频 | 需要正在产生声音的宿主和目标信号上的监听点 |
| “让乐器轨直接演奏卷帘里刚改的音” | 在 ARA 点亮「MIDI 输出」，给接收乐器轨选择 MIDI 输入并开启监听 | 需要 DAW。宿主隐藏 ARA 的 MIDI 输出时，用通道插槽的「连接当前谱面」转发 |
| “把鼓拆成分轨，或把主唱和伴奏分开” | `stems.models` 查用途、模型 ID 和输出轨，再调 `stems.split` | 可离线调用本机已安装的模型，可选 CPU 或 GPU |

## DAW 与工程格式

下表列出本版可用的工程读写途径。**能读写已有工程的某些字段、能把整套工程迁徙到另一个格式、能在宿主中实时监听，是三项独立能力。** 编辑已有工程时以本次 `query` 的 `writable` 为准。

| DAW | 给 QQ Daddy 的文件 | Agent 可以交付什么 |
|---|---|---|
| ACE Studio | `.acep` | 转为 Cubase `.cpr`、Nuendo `.npr` 或 Steinberg 轨道存档 `.xml`。反向可从这三种 Steinberg 文件建立 ACE 工程。保留情况看回执 |
| Steinberg Cubase | `.cpr` | 可离线查询与修改支持的 MIDI、CC、轨道、混音及自动化字段，在新副本中回读；可与 ACE 双向迁徙。QQ Daddy ARA 可在事件内编辑。另有 Cubase 14 的 DAWproject 途径 |
| Steinberg Nuendo | `.npr` | 同一套 Steinberg 原生工程接口，输出新的 NPR；可与 ACE 双向迁徙，并在事件内使用 ARA。Nuendo 15 另有 DAWproject 途径 |
| PreSonus Studio One | 原生 `.song` 只读、`.dawproject`；接收 ACE 时可用 Steinberg `.xml` | 可直接查询已保存的 .song 轨道、剪辑和可识别的 MIDI 音符。已在 4.6.1、6.5.2、6.6.4 的原件验证。从 Studio One 6.5 起也可走 DAWproject。把 QQ Daddy 修改后的交换文件交回宿主。接收 ACE 轨道 XML 时在宿主用「文件 → 打开」 |
| Fender Studio Pro | `.dawproject`；接收 ACE 时可用 Steinberg `.xml` | 通过交换文件编辑；接收 ACE 轨道 XML 可用「Import Files」模板。涉及淡化、标记颜色或插件状态时需在宿主核对 |
| Bitwig Studio | 原生 `.bwproject` 只读、`.dawproject` | 可直接查询已映射的原生编排和片段内音符。 5.0.9 起支持该交换格式。可编辑已有音符、轨道名、静态混音参数、片段、标记和已映射的自动化点 |
| Ableton Live | `.als` | 可编辑已映射的音符起点、时值、力度、释放力度、启用状态及片段或定位标记名称。已核对 Live 12.3.6 样例 |
| Image-Line FL Studio | `.flp` | 支持 FL Studio **20** 的 Pattern 音符起点、时值、音高、力度、声像、微调音高和释放值。已核对 20.8.4 样例 |
| Cockos REAPER | `.rpp` | 可改轨道名、片段名及片段起点和长度。时间单位为秒 |
| LMMS | `.mmp`、`.mmpz` | 可改映射到的轨道名、静音、独奏、Pattern 起点和音符字段，支持压缩工程 |
| Ardour | `.ardour` | 可读已映射的 Region 位置与长度，可改播放列表内的 Region 名和普通 Location 标记名 |

**另外四款软件有厂商记录的交换入口。** Steinberg **Cubasis 3.7.1**、**VST Live 2.2** 和 **n-Track Studio 10.2.2** 列在 DAWproject 1.0 的支持名册里。**Fender Studio** 也能导出 DAWproject。拿到这些软件生成的 `.dawproject` 时可走同一个文件接口。这四款的原生工程读写和 QQ Daddy 插件宿主实测均未确认，Fender Studio 与 Fender Studio Pro 是两个产品。[DAWproject 官方支持名册](https://github.com/bitwig/dawproject#daw-support) · [Fender Studio 的导出说明](https://www.fender.com/articles/fender-studio/from-riff-to-release-studio-one-pro-guide)

`transfer` 当前接受的方向是 **ACEP → CPR / NPR / Steinberg XML**、**CPR / NPR / Steinberg XML → ACEP**。ALS、FLP、RPP、MMP、MMPZ、Ardour 和 DAWproject 走 `summary / query / apply`，生成同格式的新副本。Studio One .song 和 Bitwig .bwproject 的新增入口支持只读查询。Fender Studio Pro 可由用户用原生 .song 试验，普通版可用原文件或会话文件夹做格式诊断。Fender 两个产品尚缺原件验证。Logic Pro .logicx 和 Pro Tools .ptx 也没有已验证的原生编辑入口。MIDI 和 WAV 可交换音乐内容，不能据此承诺整个工程的路由或插件可还原。[Bitwig 与 Studio One 的交换说明](https://www.bitwig.com/stories/transferring-projects-between-bitwig-studio-and-other-daws-333/) · [Nuendo 的交换范围](https://www.steinberg.help/r/nuendo/15.0/en/cubase_nuendo/topics/exchanging_files_with_other_applications/exchanging_files_with_other_applications_dawproject_files_c.html) · [Fender Studio Pro 的格式说明](https://support.presonus.com/hc/en-us/articles/38331471997325-Fender-Unlimited-Site-Licenses-FAQ-s)

## 试用原生工程读取

在 Windows 试用包目录里运行 QQ Daddy CLI.exe。summary 读计数，query 可按轨道、记录类型和 ID 分页。把真实 .song 或 .bwproject 作为 source，按片段和轨道核对音符。要检查未知的 Fender 会话文件或文件夹，使用 native.probe。status 为 read 表示识别到实际映射的内容；unsupported_layout 或 unrecognized 表示尚未支持该布局。反馈报告包含格式特征、版本、计数或错误类别，可由用户选择是否分享。不要据此承诺原生写回或跨 DAW 转换。

~~~json
{"op":"query","source":"D:/Music/Cue.song","kind":"note","limit":10}
~~~

## 找到接口，先做一次只读调用

Windows 默认路径为 `D:\Program Files\QQ Daddy\QQ Daddy CLI.exe`。用户可能选过其他目录。下面的 PowerShell 会先查安装登记，再用默认目录。示例直接查询分轨模型，不打开主窗口，不下载模型。

```powershell
$installKey = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{82903194-D52C-4127-ACA4-CC925EC33C11}_is1'
$installDir = Get-ItemPropertyValue -LiteralPath $installKey -Name InstallLocation -ErrorAction SilentlyContinue
if (-not $installDir -or -not (Test-Path -LiteralPath (Join-Path $installDir 'QQ Daddy CLI.exe'))) {
    $installDir = 'D:\Program Files\QQ Daddy'
}
$qq = Join-Path $installDir 'QQ Daddy CLI.exe'
& $qq --check-runtime
'{"op":"stems.models"}' | & $qq --project-api -
```

macOS 默认 CLI 在应用包内。若用户移动过应用，请使用其实际路径。

```sh
qq="/Applications/QQ Daddy.app/Contents/MacOS/QQ Daddy CLI"
"$qq" --check-runtime
printf '%s\n' '{"op":"stems.models"}' | "$qq" --project-api -
```

每次 `--project-api -` 接收一个 UTF-8 JSON 对象。Windows 有中文路径时，推荐把请求保存为 UTF-8 的 `request.json`，运行 `& $qq --project-api request.json`，避免旧版 PowerShell 管道编码损坏路径。成功取标准输出的 JSON；失败取退出码及 `error`。工程接口使用 CLI；实时音频另有下文的 stdio MCP 入口。

## 读取、修改与交付工程

下面两次请求分别读取工程指纹与音符，路径替换成用户实际文件。`query` 有后续页时按 `next_offset` 继续。先核对轨道和事件，尤其要区分同名轨。

```json
{"op":"summary","source":"D:/Music/Scene.cpr"}
```

```json
{"op":"query","source":"D:/Music/Scene.cpr","kind":"note","offset":0,"limit":32}
```

修改用 `apply`。下例针对 DAWproject；把指纹、对象 ID、字段和旧值换成本次读到的值。`destination` 用同格式新文件名。完成后对新文件再做 `query`，确认目标值并报告交付路径。遇到指纹或旧值变化，说明期间有人保存过，需重新读取。

```json
{"op":"apply","source":"D:/Music/Scene.dawproject","destination":"D:/Music/Scene-02.dawproject","source_sha256":"<summary 返回的指纹>","changes":[{"id":"<query 返回的音符 ID>","parameter":"key","expect":65,"value":66}]}
```

迁徙工程可直接发以下请求。从 `result.project`、`result.ace_project` 或 `result.xml` 取实际生成路径，检查转换报告里的媒体引用、插件、自动化、总线和淡化提示。缺素材时先定位原采样；把降级或跳过的项目告诉制作人。

```json
{"op":"transfer","source":"D:/Music/配乐.acep","format":"npr","output_dir":"D:/Music/交付"}
```

## 音频转 MIDI 与 ARA 谱面

1.4.42 的 ARA 编辑器在音头下方显示力度柱。用户可打开「力度」并在柱子的横坐标上单击，或按 Ctrl+Shift 在音符上拖动。界面显示 1 至 127；谱面音符的 `volume` 为归一化数值，写入 MIDI 力度 80 时使用 `80 / 127`。核对修改时一并比较音符的力度、音高、起点和终点。工程仍打开时，用户可以关闭再打开编辑窗口，继续撤销或重做该片段最近 48 步操作。重新载入工程后，以工程已保存的谱面为准。

电影或歌曲配乐先对齐音频事件与工程速度，再识别。`project_start_seconds` 是事件在工程中的起点，`source_offset_seconds` 是在原音频中的偏移。只选了音频的一段时，再加 `region_duration_seconds`。目标目录用尚不存在的新目录。

```json
{"op":"transcribe","audio":"D:/Music/Piano.wav","tempo_source":"D:/Music/Scene.cpr","project_start_seconds":0,"source_offset_seconds":0,"destination":"D:/Music/Piano-review-01","device":"auto","native_formats":["cpr"]}
```

- **读取独立谱面**：用 `{"op":"score.read","source":"D:/Music/Piano-review-01/Review.qqscore","offset":0,"limit":32}`。默认 B 是 QQ Daddy 的当前音符，`original:true` 可读原稿，实际保存过 Prism 参照时可传 `take:"A"`。`count` 是总数，`items` 是当前页。
- **修改与导出**：`score.edit` 传刚读到的 `revision`、音符索引及 `changes`，例如 `[{"op":"update","index":0,"pitch_midi":64}]`。编辑 Prism 参照时传 `"take":"A"`，每次改动写入 A 的独立修改稿。传 `"take":"A","original":true` 给 `score.read` 可读到识别原稿。Prism 通用、失真吉他和原声钢琴的 88 行原厂矩阵均可用 `score.pitch` 查询，行 0 对应 MIDI 21，相邻两帧间隔 24 ms。A 的 MIDI 导出也要指定 `"take":"A"`。可用 `destination` 保留修改前版本。重读新谱面的 `revision` 后用 `score.export` 指定 `.mid`、`.cpr` 或 `.npr` 目标。已有 MIDI 导出文件保留导出时的内容。
- **用户说“看刚在 ARA 里改的音符”**：目标是工程中对应音频事件保存的 QQ Daddy 状态。普通 MIDI 轨的 `query` 可能读到先前导出的快照。`score.read` 接收 `.qqscore`，不能直接传 `.cpr`。离线时按目标事件绑定定位已保存的 ARA 状态并核对谱面修订；只有外部旧谱面、无法确认事件归属时，报告缺口。无须额外插入通道插件或点「连接当前谱面」。
- **已有工程归档读取器时**：在已定位的 QQ Daddy ARA 文档流内识别 `QQSCORE1`（UTF-8 JSON）或 `QQSCOREZ`（gzip）。按文档流边界校验存储载荷的 SHA-256；压缩格式再校验解压长度。`qq-project-scores-1` 容器用 `regions[].modification` 对应目标事件的 modification ID，读取其 `score.revision` 和 `score.notes`。旧式单谱面可直接保存为根对象。若文件只有会话标识且没有完整谱面，改用确切对应的 `.qqscore` 或下述活动会话。1.4.39 的公共 CLI 没有把任意 CPR 直接传给 `score.read` 的一步命令。
- **Windows 宿主已打开时**：运行 `& $qq --prism-live panels` 和 `& $qq --prism-live sessions`。对照轨道、事件和区间，从已就绪的会话取 `session_id`，调用 `& $qq --prism-live snapshot <session_id>` 读取当前音符、工程时间与 `base`。要把修订交回原轨，核对音符绑定在该事件上，保存并回读目标工程。按轮次保留修改前后谱面、逐音差异和确认过的版本。

## 根据监听任务选择 QQ Daddy、QQ Host 或 QQ ChainScope

| 音乐人想做什么 | 用哪个入口 | 在哪里取信号 |
| --- | --- | --- |
| 听一条乐器轨经过整条效果链和推子后的声音 | QQ Daddy 普通 VST3 | 在目标通道推子后的最后一个插槽取音。要听包含声像、并行返回和发送混响的总效果，选择实际汇合这些信号的立体声编组或输出。 |
| 听 QQ Host 机架里第 3 个效果器处理前后的差别 | QQ Host Bridge 的插槽监听 | 在同一次播放里取这个插槽的 Before 和 After。即使机架有多个插件，也只需申请目标插槽。要把 Bridge 用作整轨末端监听，可把它放在推子后的最后一槽，取机架主链最后一个插件的 After。 |
| 工程没有 QQ Host，想知道 DAW 原生插槽里的压缩器改变了什么 | QQ ChainScope（插件护士） | 将 A Send 放在压缩器前、B Return 放在压缩器后，选择同一个 Group。在 B 取同一段 Dry 和 Wet，可以试听，也可以比较波形、频谱、电平和相位。 |
| 判断两条轨在什么时间、什么频段互相遮蔽 | QQ ChainScope 的 C/D Mixboard | 在已连接相应音源的 Overlay 中启用 Masking，点亮两路，采集同一时间窗的两路信号。 |

### QQ Host Bridge · 定位机架内的效果器

1. 在已配对的 QQ Host MCP 中调用 `list_bridges` 找到轨道，调用 `bridge_rack` 找到目标插件所在的主链或侧链。记下返回的 `bridge` 和 `instance`。Agent 也可以通过 QQ Host 管理机架内的插件和参数，具体操作以所连接版本列出的工具及音乐人的要求为准。
2. 调 `bridge_listen_start`，指定两个 ID、`mode:"both"` 和采样帧数，再播放目标段落。Before 和 After 来自同一次播放。Bridge 会按该槽报告的处理延迟补偿一次；比较这对信号时，额外减去一个 buffer 会造成错位。若宿主未给可靠的工程位置，仅作该插槽的相对比较。
3. 要试听，调 `bridge_listen_read`，按 `audioOrder` 区分两路。若还要测量，先查 `chainscope_capabilities`，可用时先对同一个 ticket 调 `bridge_listen_analyze`，最后再 read（成功读取后片段会释放）。这种配合只需安装插件护士的分析程序，工程内无需逐槽插入 QQ Daddy 或插件护士。

### QQ ChainScope · 在 DAW 自己的插槽间比较

使用 A Send → 待比较的效果器 → B Return 接线时，先在要读取的实例设置中点亮 **Agent MCP ON**。Windows 的 stdio MCP 配置如下。macOS VST3 的帮助程序位于 `/Library/Audio/Plug-Ins/VST3/QQ-A-Send-ChainScope.vst3/Contents/Helpers/QQChainScopeAgent`，启动参数同为 `--mcp`。

```json
{"mcpServers":{"qq-chainscope":{"command":"C:\\Program Files\\Common Files\\VST3\\QQ-A-Send-ChainScope.vst3\\Contents\\Resources\\QQChainScopeAgent.exe","args":["--mcp"]}}}
```

用 `chainscope_list` 找到已开放的实例，按角色、轨道和 Group 核对。用 `chainscope_inspect` 确认路由或读取现有计量。要听压缩器改变了什么，在 B 上调用 `chainscope_capture`，例如 `{"instance":"<B 的 ID>","buses":["dry","wet"],"duration_ms":1000}`。用同一片段编号分别调用 `chainscope_read_window`，以 `kind:"audio"` 试听两路，以 `levels` 或 `spectrum` 定量比较，结束后调 `chainscope_release`。这个流程可独立于 QQ Host 使用。停止播放后仍可能有保留的图表，判断音色应以实际收到的音频为准。

## 用 QQ Daddy 监听整条通道

按需申请目标监听点的一小段声音即可。读取已保存工程中的参数与试听当前播放是两个操作。无需逐轨导出 WAV。

将 QQ Daddy 监听服务添加到支持 **stdio MCP** 的本地 Agent 客户端。Windows 示例使用默认安装目录；支持自选路径的客户端把 `command` 换成实际 CLI 路径。

```json
{"mcpServers":{"qq-daddy-audio":{"command":"D:\\Program Files\\QQ Daddy\\QQ Daddy CLI.exe","args":["--live-audio","mcp"]}}}
```

1. 调 `list_audio_taps`，参数为 `{}`。按返回的 `host`、`name` 匹配轨道，取完整 `source`。命令行也可用 `& $qq --live-audio list`。空列表表示**当前未发现可用的 QQ Daddy 监听点**。
2. 在目标段落播放或演奏时调 `listen_audio`，例如 `{"source":"<上一步的完整 source>","seconds":2}`。每次接收接下来的 0.05–4 秒，可返回单声道或立体声。选中的一路按需取音，音频在内存中传递，无须逐轨导出 WAV。
3. 读取 MCP 返回的 `audio` 内容块；元数据含 `host_peak` 和 `encoding_gain`。只有电平、截图或工具列表时，不能据此描述音色。宿主没在输出、窗口超时或轨名重名时，核对播放状态与监听点后再取。
4. 插件面板的「谱面 MIDI」给 DAW 乐器轨送音符。Agent 想听处理后的音频时，直接取监听点，无须连接谱面。Cubase 有实时音频验证记录；接入其他宿主时，以实际能枚举监听点并收到该路音频为准。

## 拆分分轨

先用 `{"op":"stems.models"}` 看 `id`、`help_zh`、`stems`、`model_bytes` 和设备选项。选择用途时，`mdx5` 拆鼓五轨；`mdx6` 配 `layout:"native"` 分开 Ride 与 Crash；`sw6` 为全曲六轨；`kara_roformer` 用于卡拉 OK 留和声；`pure_inst` 用于提取纯伴奏。硬件可选 `auto`、`cpu` 或 `gpu`。可选权重缺失时先核对所需容量，按实际需要调 `stems.download`。

```json
{"op":"stems.split","source":"D:/Music/Drums.wav","model":"mdx6","layout":"native","device":"cpu","output_parent":"D:/Music/Stems"}
```

交付时引用 `result.output_dir` 和 `result.stems` 返回的实际路径。报告本轮检查的是保存文件、ARA 会话还是实时声音，以及真正回读到的结果。
