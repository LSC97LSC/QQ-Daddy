# 19　Logic Pro 工程读取与迁徙

适用 QQ Daddy 1.5.44 完整版和 Lite。先分清用户想查源工程、生成新工程，还是只想把诊断报告交给开发者。合成复测不用作品。处理真实作品先确认已保存的源文件，离线读取不需要打开 Logic、配置 MIDI Remote 或操作鼠标。

| 用户的目标 | 第一步 | 结束条件 |
|---|---|---|
| 从 CPR 或 NPR 转入 Logic | 读第 3.1 节，用同版桌面 CLI | 分轨核对音符、CC 和弯音，别漏纯控制轨 |
| 对比上次的 CPR / NPR | 读第 1.2 节，用 logic.verify_transfer 或旧 CLI 加专用脚本 | 逐轨查片段静音、事件归属、音频内容、速度和拍号 |
| 只复测一份工程 | 按第一节运行 logic_recheck.py | 把结果 ZIP 交还本机用户，停止 |
| 看轨道、音符、控制器或音频 | 按第二节读 summary，再用 query | 说明读到了什么、哪里不完整 |
| 转 Cubase 或 Nuendo | 用 1.5.44 桌面版 CLI，完成第二节再按第三节转出 | 新目录、事件核对和宿主验证情况 |
| 问插件能否一起迁移 | 按第四节查 au | 给出待核对项，不自动套用状态 |

## 1　只读复测

在解压后的工具目录运行。优先使用本机 Python 3.10 或更高版本，无需 pip。Windows 可将 python3 换成 py -3。使用用户指定的已保存副本，路径包括 .logicx 后缀。复测脚本旁要有同版 QQ Daddy Logic.pyz。

~~~sh
python3 -I -B logic_recheck.py --demo
python3 -I -B logic_recheck.py --logic "/绝对路径/示例.logicx" --out "/绝对路径/新的复测目录"
~~~

- 只要做合成复测，给第一条加上 `--out "./新的合成自测目录"`，无需提供工程。检查 reader 为 bundled_pyz、demo_passed 和 portable_logic_controls.readback 为 true。没有同版 CLI 时，npr_cc11_roundtrip 为 null。若另有同版程序，加 --cli 和实际可执行文件路径才会测试完整 NPR 往返。
- 第一条仅使用临时合成数据。应看到 synthetic 和 source_unchanged 为 true，track 305、region 367、audio_region 100。样例包含 5 条可确认边界但未解码的记录，所以 parse_status 是 partial。合成数字只检查工具，不代表真实工程的预期值。临时文件不能交给宿主使用。
- 第二条在工程外写一份“只回传这个-Logic-版本号.zip”。文件已存在时换新目录。只回传这份 ZIP。先在本机检查 report.json 和 结果.md，不附工程、路径、预置、日志或截图。read_ok 为 false 时照样保留报告。structure_only 仅为结构计数，不能当成成功读取。
- source_unchanged 只比较 Alternatives/000/ProjectData。若源正在保存或发生变化，等保存完成后重测。没有可读工程或 Python 时直接告诉用户缺什么，不要自行扫描硬盘或安装软件。

## 1.1　同一份工程，上次读到的数量为什么不同

先确认用户指定的是上次已保存的 .logicx。请勿为了复测先打开重存。若收到只有原工程对照入口的专用包，请按首篇说明核对是否同时需要 --target 和 --cli。它自动关联上次计数，不支持合成自测。以下完整命令仅供普通 Agent 包使用，旧记录选当时 Logic 转 CPR 或 NPR 生成的本机转换结果 JSON。没有旧记录时省去 `--previous` 和它的参数，仍能检查当前工程。

~~~sh
python3 -I -S -B logic_recheck.py --logic "/绝对路径/原工程.logicx" --previous "./转换结果.json" --out "./Logic-Compare"
~~~

先看结果 ZIP 中的 `结果.md`，再按 `report.json` 核对。真实工程应为 `synthetic=false`，且 `read_ok` 和 `source_unchanged` 均为 true。任一不满足，停在诊断阶段。多次执行要用不同的输出目录。

| comparison.status | 怎样向用户解释 |
|---|---|
| compared | 编排文件 ProjectData 一致。只列 changed 中实际有变化的计数，正值表示本次识别更多。没有差异只能说明所比计数一致。 |
| different_source | 可能重新保存过或选错工程。没有可用的前后差值，保留这次报告即可。 |
| incomplete_or_other_layout | 读取中断、结构不同、同轨混合或有多个备选。说明已读范围，不能推断整曲。 |
| invalid_report | 旧记录格式不符合要求。请保留当前结果，不编辑旧记录来凑匹配。 |

只比较旧版单列的项目。旧报告没有程序切换一栏时，不能按 0 比较。比对码只检查 ProjectData，不检查外部媒体是否被替换。不回传旧 JSON、比对码、工程、音频和日志。

## 1.2　目标文件还在时，逐轨查错

如果要确认某个音符或弯音是否迁到正确的位置，请同时核对源编排和上次输出的 CPR 或 NPR。先和用户确认两份文件是对应的原件。下列检查只读文件，不会新建工程。支持能完整定位目标的 d109 编排及对应的 QQ Daddy 原始转出结构。

**已安装 1.5.44 的桌面 CLI** 可以直接运行 `--project-api`，传入以下 JSON。路径要换成实际绝对路径。只检查用户指定的这一对文件时可以省略两个指纹字段。要核对上一次转出，必须把原转换结果中的 source_sha256 和 output_sha256 分别填入请求里的 source_sha256 和 target_sha256，并检查返回的 both_hashes_supplied。

~~~json
{"op":"logic.verify_transfer","source":"/实际路径/原工程.logicx","target":"/实际路径/Project.cpr"}
~~~

**已有旧转换结果和 1.5.32 或更新的 CLI** 时也可以用同包脚本。它用包内的读取器查源，向本机已安装的 CLI 分页读取目标。旧转换报告只作比对依据。命令中的路径必须由你独立核对。私有复测包已有上次计数，请按该包首篇操作。

~~~sh
python3 -I -S -B logic_recheck.py --logic "/实际路径/原工程.logicx" --previous "/实际路径/转换结果.json" --target "/实际路径/Project.cpr" --cli "/Applications/QQ Daddy.app/Contents/MacOS/QQ Daddy CLI" --out "./新的逐轨报告"
~~~

先看 CLI 的 result 或结果包里的 existing_target。若是复测包，须确认 both_fingerprints_matched 与 target_unchanged 均为 true。different_source、different_target、missing_output_binding 表示无法核对旧文件，不能算成事件差异。目标结构变动会给出 layout_mismatch。手动重排或增删轨道的工程不适用。

| status | 该怎么做 |
|---|---|
| events_match | 说明受检事件逐轨一致。记录 MIDI 数、音频区域、速度和拍号核对结果。 |
| limited_match | 只报告实际核过的部分，列出未核实的音频、片段、元数据、堆栈或精度限制。 |
| differences | 查 different_rows 的行号和不同字段。另看 tempo_match、meter_match 和 audio_geometry_match。总数不变也可能出现差异。 |

**核对已有工程时，按下面四步判断，不能只比事件总数。** 旧版没有的新字段按未核实处理。

1. 先查 track_names_match、placeholder_names_matched 和 no_region_rows。按编排行号、轨道类型和原名逐行匹配，重名轨保留各自的事件。logic_diagnostics.metadata 独立比较 MetaData.plist 的轨数和使用中的媒体文件名。conflict 表示清单有差异，absent 或 unavailable 表示无可用的独立记录。unplaced_midi_rows 只标出带有未放置 MIDI 数据线索的行。未确认实际发声前，不要把它写入或删除占位轨。
2. 查 midi_parts.status、midi_part_mute_verified 和 midi_part_events_verified。逐个比起点、长度、源偏移、静音、事件数和事件所属片段。用 960 PPQ 核对通道、位置、音高、力度、时长、CC 编号和值、弯音和程序号。零力度音符会单独写成力度 1 的静音片段，核对按这一规则展开。片段相符不代表轨道的静音、独奏和自动化相符。
3. 查 audio_geometry_match、pcm_verified 和 pcm。音频区域的时间、源偏移与时长差必须小于源采样率下的半个采样，静音必须相同。null 表示缺少必要信息。脚本在本机对比包内 WAV 或 AIFF 与原始转出目录 Audio/Audio-0001.wav 等文件的采样率、声道、位深、帧数和全部采样内容。按区域计数，共用文件复用一次核对结果。different 表示查到差异，unavailable 表示没有核实，见 unchecked_rows。若这一类对象本来就没有，相关布尔值为 false，按不适用处理。
4. 发现 differences 就按 different_rows 指定的源行号查字段，保留原件，停止交付。即使文件级通过，仍需在目标宿主核对音色、堆栈层级、自动化、路由和回放。subtick_audio_rows 与 subtick_midi_rows 只表示原位置字段有未解释的细分，不能混同于 960 转 480 PPQ 后可精确保留的半刻度。新转换保留原值到本机转换结果的 logic_transfer.unresolved_placement_fields，回传包不含这些值。

## 2　先核对源文件

桌面程序用 QQ Daddy CLI 加 `--project-api -`，便携程序用 `python3 "QQ Daddy Logic.pyz" --project-api -`。每次从标准输入提交一条 UTF-8 JSON。把占位路径换成实际绝对路径。MCP 对应 project_summary、project_query，去掉 op 即可。两者都在读磁盘副本。

~~~json
{"op":"summary","source":"/示例/工程.logicx"}
{"op":"query","source":"/示例/工程.logicx","kind":"track","offset":0,"limit":100}
{"op":"query","source":"/示例/工程.logicx","kind":"region","track":"从上一步复制完整的轨道 id"}
{"op":"query","source":"/示例/工程.logicx","kind":"note","offset":0,"limit":100}
~~~

- 每页 source_sha256 要相同，按 next_offset 翻页直到 null。用完整 id 区分同名轨。d109 的 arrange_row 是从 1 开始的编排行号，16 位行号须与通道引用匹配。主输出不计为编排轨。普通时间值为每四分音符 960 tick，MIDI 通道从 1 开始。
- 对支持的 d109，可分别查询 region、note、cc、program、pitch_bend、audio_region、tempo、meter。只有 CC 的区域也有意义。subtick_raw 是未换算的原始字段，不要给它擅自指定时间单位。只读的 d109 不支持就地编辑。较早修订版的写入以 writable 和 editable_notes 为准。
- 检查 logic_arrangement、parse_status、transfer_ready、gap_count 和 warnings。blocked 说明只能确认此前的区域。记录 ordinal、reason 与 type_hex，不绕开保护。unresolved_audio 先检查工程包下 Media/Audio Files、格式和片段范围。便携版在没有外部音频库时检查常见 WAV、扩展 WAV 和 AIFF 头。实际样本内容请在本体转出后核对。多备选工程请先在 Logic 另存单一 000 副本。
- skipped_ff 是可确认边界、内容仍未知的记录数，other_0x51 也未解释。partial 必须向用户说明缺项。transfer_ready 仅判断支持的部分是否具备文件转换条件。不要把可读、可写和宿主能打开混为一谈。

### 遇到“空轨很多”或“CC 为 0”

1. 读 `logic_diagnostics.scan_complete`。若为 false，直接报告中断位置，`no_region_count` 为 null。只在成功扫描的范围内计数。
2. 读 `no_region_rows`。这些是源编排中未识别到区域的行号，从 1 开始。默认保留 MIDI 占位行。确认堆栈成员后参见第 3.0 节。查 `query(kind=track)` 的 `values.arrange_row` 和 `content`，把纯控制轨、只有程序切换的轨、带区域却没有可见事件的轨和未发现区域的轨分开。堆栈标记和共用通道只是线索，可以重叠，不能据此删轨。
3. 读 `cc`。raw 是解码出的 CC 总数，in_regions 是区域内的数量，包含静音区域中的 muted，区域外的 outside 不写入。by_controller 只统计区域内的 CC 编号。例子中若 raw 为 4、outside 为 2、muted 为 1，目标文件应读到 2 个 CC，其中 1 个在静音区域。
4. 看到 `none_detected` 只说“可识别的 MIDI 区域未检出 CC”。`outside_only` 表示发现的 CC 全在区域外，`partial_scan` 表示扫描中断，`unresolved` 表示还存在未解码内容。轨道自动化不属于这里的 MIDI CC。即使找到部分 CC，也要检查 `opaque_records`。

## 3　保留可识别的区域转出

只在用户要转出时使用桌面版 CLI。便携版不生成 CPR 或 NPR。输入使用完整工程包，输出选包外目录。转 Cubase 把 npr 换成 cpr。

~~~json
{"op":"transfer","source":"/示例/工程.logicx","format":"npr","output_dir":"/示例/新目录"}
~~~

- 核对 result.source_sha256 与事先所读一致。比较 result.verified_counts 的 note、cc、pitch_bend、program、audio 与可见事件数。pcm_verified 统计核对过的音频文件数，多段音频可共用一个文件。交付整个新目录，包括 Audio 和转换报告。
- 超出剪口的事件会被裁切。原始零力度音符拆到静音片段，力度占位为 1，不能把这部分解除静音。保留静音片段可能增加目标片段数。半 tick 的比较要先换算时基。若 initial_tempo_extended 为 1，原首个速度点晚于起点，已用一致的固定速度补齐开头。先对照首尾落点，不要据此平移所有音频。
- 其他方向见第 17 篇。导出 MIDI、RPP 或 DAWproject 走简化路径，按时间换算活动片段，不能代替原生分片。CPR、NPR 反向转 Logic 见下节。
- 对 d109 → CPR / NPR，先读迁徙说明，再逐项看 `logic_transfer.counts` 中的 in_regions 和 readback。音符、CC、弯音、程序切换和音频区域逐项相符后，仍须列出 `partial_reasons` 中的裁切、跳过、精度变化等具体问题。complete 仅指已识别编排范围内的文件核对通过，不能担保占位轨原先为空或混音相同。
- readback_verified 只证明文件回读。Logic、Cubase 或 Nuendo 实际打开、播放、重存和听感需单独验证。重点检查首拍、剪口、静音、尾音、音量、路由、堆栈和音源。

### 3.0　先决定是否保留堆栈层级

通常直接转。没有区域的行默认以同名 MIDI 占位保留，转换标记为 partial。这里的 empty_tracks 是未识别到区域的行数，包含有堆栈标记的行。不能据此删轨、合并鼓组、补音符或把编排报为完全还原。

只有确认了堆栈成员才使用以下选项。此功能适用于 1.5.44 起的桌面 CLI 和 d109 编排，完整版、Lite 用法相同。GUI 仍用默认的平铺排列。不要把选项发给实时 MCP 或便携读取器。

1. 在已保存的 Logic 副本确认堆栈已展开、所有成员都能对应到源编排行号。用户正在别的工程工作时不要切换现场。已有可靠的源端核对记录也可以使用，不能按轨名、相邻鼓轨或下一个堆栈推断边界。
2. 读 summary 的 source_sha256 和 logic_diagnostics.no_region_stack_rows，再按 query 的 arrange_row 逐行对照。行号从 1 开始，包含表头，不计目标宿主额外显示的系统通道。下例假设第 3 行是已核实的表头，成员为第 4 到 8 行。last_row 含末行。用实际绝对路径、指纹和行号替换示例值。

```json
{"op":"transfer","source":"/work/In.logicx","output_dir":"/work/Out","format":"cpr","logic_stacks":{"source_sha256":"<本次 summary 的源指纹>","ranges":[{"header_row":3,"last_row":8}]}}
```

3. 转 Nuendo 把 format 改为 npr。多个堆栈可以并列或完整嵌套。范围交叉、越界、遗漏内部表头、源版本改变、表头有区域、存在共享通道或未放置 MIDI 线索都要先查明。不要绕过拒写。边界不明时保留平铺顺序并报告限制。
4. 这只把已确认的表头替换为普通文件夹，保持行数和成员顺序。不会创建求和总线、重建多输出、自动挂载音源或指定硬件端口。核对 result.logic_transfer.host_review.folder_ranges 与 placeholder_rows。复核时原样带上本次的 logic_stacks 和源、目标指纹。

```json
{"op":"logic.verify_transfer","source":"/work/In.logicx","target":"/work/Out/实际新目录/Project.cpr","source_sha256":"<本次 summary 的源指纹>","target_sha256":"<转换返回的 output_sha256>","logic_stacks":{"source_sha256":"<本次 summary 的源指纹>","ranges":[{"header_row":3,"last_row":8}]}}
```

5. 先看 status。layout_mismatch 要查是否漏传范围，再查 different_track_types 或 different_folder_rows。folder_layout_verified=true 表示目标层级符合所给范围。limited_match 仍须列出限制。核对文件夹以外的音符、CC、弯音、片段及 PCM。目标工程和同级 Audio 目录一起保留。

### 能打开但听不到时

- 先查看迁徙说明和 host_review。all_audio_regions_muted_rows 表示这一行全部音频区域原来就静音。轨道按钮可以没亮。不要替用户解静音或移动片段填空。
- midi_rows 按源行列出事件通道和未静音区域的有效音符数。检查 different_rows 的 midi_output_selector 和 midi_parts.channel_selector_unchecked_rows。通道选择、是否分配乐器、声音能否送出要分别核实。纯控制轨可以没有音符。
- 授权后在副本核对音源、MIDI 输出、音频输出总线、实际设备及启用的 Control Room。保存后重开核对层级，再试听同一段。没有宿主证据时把播放标成未验证，明确哪些行仍需查明。

## 3.1　Cubase 或 Nuendo 转 Logic，再转回去

用 1.5.44 桌面 CLI 的 `--project-api -`，逐条发送 JSON。把示例路径换成本机绝对路径。只处理已保存的副本，不需要接通实时 MIDI。仅做合成自检时见第一节。

1. 先查询原件。分别把 kind 换为 note、cc、pitch_bend，按 next_offset 翻完。按轨道 ID 或来源索引记录总数、通道和位置。同名轨要分开记，整条轨没有音符也可能有表情、踏板或弯音。
2. 核对文件未变，保存第一步的 source_sha256，完成后与 result.source_sha256 比较。transfer 不接受 source_sha256 入参。目标目录放到工程包外。读返回值 result.project，路径不能凭文件名推测。
3. 再对写出的完整 Logic 包查这三类事件。回转时用实际生成的包路径，重新记录这份包的指纹，format 选 npr 或 cpr，另存后同样回读。位置换算用 start_tick 除以对应 ppq。Logic 每拍 960 tick，CPR / NPR 每拍 480 tick。不可直接比较原始 tick。

~~~json
{"op":"query","source":"/工作副本/例.npr","kind":"cc","limit":100}
~~~

~~~json
{"op":"transfer","source":"/工作副本/例.npr","output_dir":"/工程外/第一次","format":"logicx"}
~~~

- 对照原件、source_counts 和写后查询。支持的原生路径有 logic_midi.readback_verified 和 logic_midi.controls_only_tracks。例子中独立 CC11 在第 16 通道，值 83，源位置 120 tick，写入 Logic 后为 240 tick，回到 NPR 为 120 tick。弯音查询为 -8192 到 8191。只核对条数会漏掉换轨、错位或数值错误。
- 看到 0 个音符时先查控制点。源有控制而目标没有，即使返回 complete 也停止交付。先记录实际程序版本、缺失事件类型以及三步的计数，不上传作品。旧版自检通过不能证明保留控制轨。
- 写入 Logic 使用已识别的音符、7 位 CC 和 14 位弯音点，按轨建立 MIDI 区域。混合事件区域只读，改音符前核对 editable_notes 和 writable。程序切换、自动化曲线形状、路由和音源音色需单独核对。原生编排 d109 只读。不要把便携版的自测当成安装版转换或宿主试听。

## 4　读取 AU 插件状态线索

~~~json
{"op":"query","source":"/示例/工程.logicx","kind":"au","limit":20,"offset":0}
~~~

按需查询，可独立于编排读取。inventory.records 包含辅助记录，不等于插件数量。identified 表示读取到 AU 类型、子类型和厂商标识。按本次文件指纹和 au/编号核对来源。container_hint 和 slot_hint 未验证为轨道或插槽。每条 variants 分列可识别状态字段的名称、长度、封装线索和处理器或控制器角色。multiple_fields 表示存在多个候选字段，state_fields_differ 表示两份可识别状态字段的内容不同。

不要把文件名、同名插件或状态字节相似当成 VST3 匹配成功。缺承载通道与缺控制器状态应分开记录。此查询不返回预置正文、不载入插件、不写入 VST3。没有确定的插件适配、目标承载通道、实例回读和宿主重开试听证据时，只能交付编排并列明待还原的插件。
