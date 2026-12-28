# QQ Daddy 工程迁徙与音频转MIDI

## 工程迁移

- Windows 上先从安装器的注册信息取实际安装目录。PowerShell 可用 `Get-ItemPropertyValue -LiteralPath 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{82903194-D52C-4127-ACA4-CC925EC33C11}_is1' -Name InstallLocation`，再用 `Join-Path` 拼上 `QQ Daddy CLI.exe`。第一次调用也可直接转换。
- 安装后直接调用安装目录的 `QQ Daddy CLI.exe`。主窗口、ACE Studio、Cubase 和 Nuendo 都可以关着。将 UTF-8 JSON 传给 `--project-api -`，例如 `{"op":"transfer","source":"D:/Music/配乐.acep","format":"npr"}`。源工程目录是默认输出位置，指定 `output_dir` 可更改。读取进程退出码及标准输出的 JSON。从 `result.project`、`result.ace_project` 或 `result.xml` 取实际文件路径，并检查回执中的 warnings。
- 读取最后保存的工程即可进行离线转换。CPR 和 NPR 是可直接打开的工程，XML 可导入已有时间线。XML 的色号由接收工程的色盘解释。
- ACE 交付给 Studio One 或 Fender Studio Pro 时，后台选择 `"format":"xml"`，读取 `result.xml`。Studio One 用「文件 → 打开」，Fender Studio Pro 用「Import Files」模板。两家厂商确认的是轨道存档导入。淡化、标记颜色、VST3 状态及回传 ACE 的过程仍待实机验证。[PreSonus 说明](https://support.presonus.com/hc/en-us/articles/210044053-Studio-One-Can-I-open-projects-from-another-DAW-in-Studio-One) · [Fender Studio Pro 手册](https://downloads.ctfassets.net/mdpgzc1lmx9t/4a95Tj0SfvdaC3VC5IvVMG/7c6732e98c4f8b6b097f7907982d88a6/UM_Fender-Studio-Pro_EN.pdf)
- 音频引用原文件。源 WAV 移动后需要重新定位。文件显示名、音频池实体和时间线事件是三个不同对象，同一 WAV 可以对应多个位置、裁切、音量和静音状态。
- 片段时间要同时考虑起点、源偏移及可听长度。轨道推子、事件增益、事件静音和淡化各有自己的含义。已验证的默认 S 形映射可保留为可编辑淡化，其他曲线的处理以每次转换报告为准。
- VST3 状态与插件类 ID 绑定，通道布局、路由、总线和自动化另行记录。读取到某个参数与目标宿主能回放同样声音是两种结果。自动化、和弦、标记及编排的可写项目以参数 API 的 gaps 为准。
- Steinberg 原生工程中的同名标记可能是数据字段或类声明。历史版本曾把字段识别为类引用，产生了可打开却缺失 MIDI 轨的工程。修正后的宿主重存能保留 MIDI 音符和轨道。
- MIDI 文件保留速度图、拍号、音符起止及力度。要与绝对秒对齐，应放在工程零点并使用匹配的速度图。960 PPQ 的拖出文件有刻度取整误差。宿主可能按休止处分段，并按本机偏好建立乐器轨。

## 工程时钟、扒谱与继续编辑

- 给已保存的 CPR 或 NPR 写整张速度或拍号表，调用 `set_tempo_map`。先用 `summary` 获取 `source_sha256`，再指定同格式的新文件。原工程里各有一个点也可直接扩充。传入的每张表从 tick 0 开始、按位置递增，省略的表沿用原工程。每四分音符 480 tick，速度点为阶梯变化，拍号在小节开头切换。回执给出写入的点数和新工程的 SHA-256。等数量整体移动时按原有顺序保留每个点的属性。增删时默认按 tick 匹配。若在增删的同时移动已有点，请给该行提供旧位置 `source_tick`。新点可以显式写 `source_tick: null`。

```json
{
  "op": "set_tempo_map",
  "source": "D:/Music/Film.cpr",
  "source_sha256": "<summary 返回的 SHA-256>",
  "destination": "D:/Music/Film-aligned.cpr",
  "tempos": [{"tick": 0, "bpm": 72}, {"tick": 1920, "bpm": 80}],
  "meters": [{"tick": 0, "numerator": 4, "denominator": 4}, {"tick": 7680, "numerator": 3, "denominator": 4}]
}
```

- 工程和原音先对齐。读已保存的 CPR、NPR 或带速度和拍号的标准 MIDI。`tempo_source` 提供工程时钟，`project_start_seconds` 是片段在工程内的绝对秒，`source_offset_seconds` 是片段在原 WAV 中的起始秒，`region_duration_seconds` 是原音可听时长。匀速拉伸可另给 `project_duration_seconds`。对未校准的原生曲线，请提供由宿主导出的速度 MIDI。
- `transcribe` 默认使用本机附带的独立音高模型，原始 PITCH 和音符以原始 WAV 的时间零点计。使用 `score.pitch` 时，以谱面回执中给出的键域、首帧秒数、帧间隔为准。旧版 Prism 分析谱面和新模型的帧间隔不同。长谱面须携带相邻的 `.qqpitch` 数据。
- 例中对齐到每四分音符的四等分，`max_shift_ms` 为 0 时保留演奏起音，设为正值才启用限幅吸附。`original` 仍保留原稿。`device` 接受 `auto`、`cpu`、`gpu`。

```json
{"op":"transcribe","audio":"D:/Music/Bass.wav","destination":"D:/Music/Bass Review","tempo_source":"D:/Music/Film.cpr","project_start_seconds":15.25,"source_offset_seconds":2,"region_duration_seconds":8,"subdivision":4,"max_shift_ms":0,"device":"auto","native_formats":["cpr","npr"]}
```

- 向宿主原工程交付用 `Project.mid`，落在工程零点。`Original.mid` 和 `Edited.mid` 是源时间线文件。需要把匀速拉伸的演奏送回原工程时，可设 `"native_formats":[]` 并用 `Project.mid`。对音乐时间不足的素材，可提供同源鼓轨、速度 MIDI 或人工拍点。界面会标识尚待确认的节拍。
- `score.read` 返回音符索引与 `revision`，`score.edit` 用刚读回的修订号。`score.export` 按同一修订导出 MID、CPR 或 NPR。人或其他 Agent 先保存时重新读取修订。已导出的宿主 MIDI 轨是导出时的快照。
- QQ Daddy ARA 可在宿主给出的速度和拍号下核对音符，原信号与内置 QQ 导听钢琴分别调节。`对照原稿` 与 `恢复原稿` 可应用于框选音高和起音范围。原 WAV 和 QQ 谱面可在未安装原厂 Prism 的机器上继续使用。`.ara` 已有归档可作为单独读取的旧资料。

## 识别算法 A/B

同一谱面中，A 表示 Aurally Sound 原版 Prism 的实际识别，B 表示 QQ Daddy 独立推理。默认进入 B，单击 A/B 切换。交给制作人核对时引用同一份 WAV，并保留来源、完整媒体 SHA-256、源帧数、采样率、分析区间和两边的音符数。自备参照可来自同源 `.qqref` / `.ara`，或由用户显式选择使用本机已授权的原厂插件生成。没有检测到原厂 Prism 时，A/B、生成与选择参照控件为灰色；两份独立标准 MIDI 仍可在其他 DAW 里离线对听。`对照原稿`、`恢复原稿` 适用于用户编辑和原稿的比较。

新建谱面时，给 `transcribe` 传 `"generate_prism_reference":true`，或用 `prism_reference` 指定已绑定同一 WAV 的参照文件。已有编辑的谱面可用 `score.reference` 附加 A，传入 `source`、刚读回的 `revision` 和上述两种来源之一。A 保存原始 Prism 识别和独立的修改稿。对 A 使用 `score.edit` 时传 `"take":"A"`。用 `score.read` 加 `"original":true` 读所选页的原稿。`score.read`、`score.pitch` 和 MIDI 格式的 `score.export` 可传 `"take":"A"` 或 `"take":"B"`。要把 A 带到另一台机器，可用 `score.export` 写入 `.qqref`，长录音需一并携带同目录的 `.qqpitch` 文件。

随包变速和弦的原厂/独立结果为 42/44 音，GuitarSet 实录摇滚吉他为 43/63 音。音符数使用整个 A/B 片段。评测表按冻结的计分区间统计，吉他使用截取范围中的内部区间。

## 原生文件夹与分轨的后台入口

所有操作通过安装目录的 `QQ Daddy CLI.exe --project-api 请求.json` 或 `--project-api -`（UTF-8 标准输入）执行。返回 JSON。新目标文件应使用新名称。工程与所有宿主可处于关闭状态。

1. 用 `{"op":"track_tree","source":"D:/Music/Edit.cpr"}` 获取 `source_sha256` 和嵌套的 `tracks`。轨道 ID 属于当前这次读取，新文件需重新读取。系统 I/O、专用编组通道及其系统文件夹由程序保留。
2. 新建支持 `{"op":"create_project","destination":"D:/Music/New.npr","tracks":[{"type":"folder","name":"Suno 分轨","children":[{"type":"audio","name":"Lead Vocal","muted":true}]}]}`。可在音频规格中提供原 WAV 的绝对路径和以秒计的事件参数。
3. 调整已有工程时使用 `arrange_tracks`。根 `tracks` 是完整的可编排轨布局，原轨 ID 各保留一次。既有文件夹只写 `{"id":"t2"}` 会保留其当前子树；显式给出 `children` 可移动或重排。仅改名时优先使用 `track_tree` 后接 `rename_tracks`，在 `changes` 中写轨道 ID、旧名 `expect` 和新名 `name`。支持已识别的普通音频、MIDI、乐器和文件夹轨。编辑完整树时也可用 `name`，既有音轨的 `muted` 调节通道静音。请求遗漏、重复引用或源指纹改变时返回错误。示例中的 ID 需用实读值替换。

```json
{"op":"arrange_tracks","source":"D:/Music/Edit.cpr","source_sha256":"<track_tree 返回值>","destination":"D:/Music/Edit-grouped.cpr","tracks":[{"type":"folder","name":"Suno 分轨","children":[{"id":"t3","muted":true},{"id":"t2"}]}]}
```

4. 用 `{"op":"stems.models"}` 获取本机支持的模型 ID、输出名称及设备选项。`stems.split` 支持所有分轨类别，`drums.split` 可用于两种鼓模型。输出目录可指定 `output_parent`。结果使用 `result.output_dir` 和 `result.stems` 中的实际路径。同名目标依次追加空格和 `(2)`、`(3)`。
5. 需要独立 Ride 与 Crash 时请求 `{"op":"drums.split","source":"D:/Music/Drums.wav","model":"mdx6","layout":"native","device":"auto"}`。将 `layout` 改为 `five` 可把两轨按原始电平合并成 Cymbals。五轨模型 ID 为 `mdx5`。全曲六轨选 `htdemucs_6s` 或 `sw6`，分离全部人声选 `vocals_big`，纯伴奏选 `pure_inst`，卡拉 OK 选 `kara_roformer`，主唱／和声／纯伴奏选 `vocal_trio`。
6. `{"op":"drums.attach","source":"D:/Music/Edit.cpr","source_sha256":"<当前指纹>","destination":"D:/Music/Edit-drums.cpr","track_id":"t3","stems_dir":"D:/Music/Drums"}` 引用此次输出的五个或六个鼓 WAV。新工程中原鼓轨静音，旁边的同名文件夹收录各鼓轨，事件沿用原起点、源偏移、时长和静音状态。
