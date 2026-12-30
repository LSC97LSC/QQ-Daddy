# 19　Logic Pro 工程读取与迁徙

适用 QQ Daddy 1.5.54 完整版和 Lite。先分清用户想查源工程、生成新工程，还是只想把诊断报告交给开发者。合成复测不用作品。处理真实作品先确认已保存的源文件，离线读取不需要打开 Logic、配置 MIDI Remote 或操作鼠标。

| 用户的目标 | 第一步 | 结束条件 |
|---|---|---|
| 从 CPR 或 NPR 转入 Logic | 读第 3.1 节，用同版桌面 CLI | 分轨核对音符、CC 和弯音，别漏纯控制轨 |
| 对比上次的 CPR / NPR | 读第 1.2 节，用 logic.verify_transfer 或旧 CLI 加专用脚本 | 逐轨查片段静音、事件归属、音频内容、速度和拍号 |
| 只复测一份工程 | 按第一节运行 logic_recheck.py | 把结果 ZIP 交还本机用户，停止 |
| 看轨道、音符、控制器或音频 | 按第二节读 summary，再用 query | 说明读到了什么、哪里不完整 |
| 转 Cubase 或 Nuendo | 用 1.5.54 桌面版 CLI，完成第二节再按第三节转出 | 新目录、事件核对和宿主验证情况 |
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

**已安装 1.5.54 的桌面 CLI** 可以直接运行 `--project-api`，传入以下 JSON。路径要换成实际绝对路径。只检查用户指定的这一对文件时可以省略两个指纹字段。要核对上一次转出，必须把原转换结果中的 source_sha256 和 output_sha256 分别填入请求里的 source_sha256 和 target_sha256，并检查返回的 both_hashes_supplied。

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
3. 先看 `audio_geometry_match` 核对每个片段的起点、剪口和静音，再看 `pcm` 核对媒体。按区域计数，`identical` 是同率原样复制，`resampled` 是重新从源文件重采样、再与输出整份浮点 WAV 比对通过。两者之和是 `matched`。`different` 表示不符，`unavailable` 表示未核实。没有音频时这一项不适用。`null` 或 `mixed_rate_review` 有记录时不要按未知时长修剪。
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

### 1.5.54　从 Logic 转到 Cubase 或 Nuendo

1. 日常转换用第三节的 `transfer`。支持的扩展编排转到当前 48 kHz 模板时，原素材留在 Logic 包里。不同采样率的本地音频会在新目录的 Audio 里生成 32 位浮点 WAV，分别换算每个片段的剪入、剪出，工程起点不动。同率素材保留原 PCM。遇到旧版混合采样率偏快时，请从原 Logic 包重新转出，别改旧 WAV 文件头。
2. 看 `logic_transfer.audio_copy` 的 `target_rate`、`unchanged_pcm_files`、`resampled_files`、`resampled_regions`。核对源与目标时使用上文的 `logic.verify_transfer`。连同 Audio、转换结果和附加记录保留新目录。文件核对不代表已试听。
3. 普通转出被拦住时，先报告具体限制。仅在用户明确需要核对副本时，使用桌面 CLI 的独立请求。它仅接受可定位、能保留附加记录的已识别情况，不会自动忽略异常。将路径和指纹换成实际值。

```json
{"op":"logic.reference_copy","source":"D:/Test/Source.logicx","source_sha256":"源编排指纹","format":"npr","output_dir":"D:/Test/Review"}
```

如需要已确认的首速，用下文的 `logic_review`。输出为 `REVIEW-ONLY`，`transfer_complete` 为 false。核对时使用 `logic.verify_transfer`，同时提供两个文件指纹并加 `"reference_only":true`。明确告知用户哪些部分仍有疑点，不能当完整工程交付。不要改名绕开标记。

### 1.5.54　核对宿主另存或改名的工程

只想知道先前转出的工程在宿主另存后有哪些变化，直接用已有文件。无需重新迁徙或再开一次宿主。

1. 找到同一份已保存的 Logic 工程、原始转出目录（含工程、`转换结果.json` 和原有的附加记录）及宿主另存的副本。保留各自的 Audio 目录和文件名。
2. 用桌面 CLI 的 `logic.verify_transfer`。把 `target` 指向宿主另存的新文件，`target_sha256` 填这个新文件的实际指纹，`source_sha256` 填原编排指纹。另加 `host_receipt`，指向最初转出目录的 `转换结果.json`。原来是核对副本时再加 `reference_only: true`。原文件、原清单、附加记录与素材需保留。本次支持 1.5.49 至 1.5.52 和 1.5.54 的对应转出件。看 `host_copy_check`，优先处理 differences 和 needs_review，limited_match 只代表已核对部分相符。此入口不启动宿主。
3. 分开看文件内容与片段时长。音频内容一致时，若文件和素材池的采样率不同，工具会同时列出两组时长。需要确认实际播了多久时，单独核对该片段的宿主输出，不能直接按较短的读数裁剪素材。
4. `blocked` 表示还不能核对，`differences` 表示发现差异，`needs_review` 表示有待确认的项目，`limited_match` 仅代表已检查的部分相符。旧版未保存的调号单列。转出文件的音源、混音和绝对时间码需另行核实。只回传脱敏反馈 ZIP。

### 1.5.51　Logic 转 Nuendo、Cubase 时如何查漏拍号

**先看整首有几次换拍，再逐处核对。** Logic 会把拍号和调号写在同一段数据里。现在读取器会检查到末尾，遇到已识别的调号记录会继续找后面的拍号。已识别的额外调号另存，不代表目标工程已经还原调号。无法确认记录边界时停止，不会只核对前半段就报告成功。

1. 先核对要迁徙的源存档。若已有同工程记录，沿用已确认的事实，保留原件和旧输出。调号和拍号是不同的内容，音符区域里的同类标记也不能当作拍号。
2. 旧的 1.5.52 独立工具可以用 `--expect-meters "0=4/4,360960=3/4"` 检查单份源工程。仅在外部已知完整拍号表时使用，示例表示前 94 小节 4/4、第 95 小节起 3/4。按源工程的 960 PPQ 填写起点和所有变化，参数只负责核对。其他工程不能照抄。该选项不属于桌面 CLI。
3. 看本机核对结果的 `source_meters_960` 和 `meter_checks`。对照源与目标的拍号、次序及位置。目标用 480 PPQ，示例中的 360960 tick 应读回为 180480 tick。回传汇总只列点数和核对结果，具体位置与指纹保留在本机。
4. 源文件中的记录读全、目标回读一致、宿主重开后听起来正确是三项不同的检查。旧版本只报拍号匹配时，若用户说明存在调号和换拍，应复查后续拍号。已手工补全的工程保留，未经授权不要覆盖。

### 1.5.50　只接着处理上次未转出的工程

独立转换工具可以核对前一次保存的源工程指纹，把起始速度、未定位的 MIDI 和其他位置问题分开列出。已通过的文件保留原结果。用户授权制作核对副本时，解压独立工具，读 00-给 Agent 读.md。下列参数只供独立工具使用。

~~~sh
python3 -I -S -B run.py --target npr --with-reference --previous "/旧结果/仅本机-04/仅本机核对.json" --logic "/待核对.logicx" --out "/全新输出"
~~~

1. 每次带 --previous 只传一份源工程。它只比对 ProjectData 内容，不代表音频一致。旧记录与本次内容不符时停止，先核实原件。仅传一份时，新的本机目录和 --facts 里的编号都从 1 开始。
2. 看 report.json 中这一份的 same_saved_source、reference_checks 和 reference_refusal。若初始速度缺证据，只有同一份已保存工程从起点到首个速度点的恒定速度已经核实时，才可用绑定源指纹的 --facts。禁止猜一个速度试到通过。
3. 某些 d009 工程同时缺少起始速度且带 0x32/0x88 区域头。若有成对记录只有行号线索，没有时间线位置，核对副本保留两份原始记录，按原件重读比对。unplaced_midi_rows 只在本机记录里，不能据此加音符、删除疑似空轨或声称完整还原。缺失媒体、未识别的位置、核对失败仍须停止。
4. 核对结果必须看 reference_only、local_references、音频和逐事件检查。核对副本只能用于对照。原始记录及指纹均留在本机。对外只提供用户同意分享的汇总。

### 1.5.49　把实际转换和只读检查分开

收到《Logic 1.5.49 转换与核对》独立 ZIP 后，按 00-给 Agent 读.md 执行。独立工具在目标处于授权范围时用 `--target npr` 转 Nuendo，`--target cpr` 转 Cubase。只读结构要明确选 `--inspect-only`，不会检查真实音频或生成工程。未选任务就停止。看反馈要先查 requested_targets，空数组表示没有请求任何目标。普通结果看 targets 和本机 local_outputs，拿到本次产物后再按授权检查宿主。以上参数属于独立包的 run.py。

经用户同意生成不完整的核对副本时，在实际转换命令上另加 `--with-reference`。普通迁徙优先，只有遇到特定可定位的记录才考虑核对副本。位置静音而区域开启时临时保留静音，特定 0xfe/0xaa 记录和成对的 0x32/0x88 区域头保留原始字节和位置，未按空白丢弃。缺起始速度时需要已核实的本地数据，或工程头与每个时间锚点都能支持的推算。推算只用于核对副本。普通转换与严格验证的限制保持不变。

核对副本只在 reference_targets 和本机 local_references 中列出，文件名为 REVIEW-ONLY，状态为 reference_only。逐项说明 reference_info 和 reference_limits。回读匹配只针对选定的已识别内容，不表示这些疑点已解决。禁止把核对副本作为正式交付。不能定位边界、源变动、媒体不全或音频比对不通过时，不能使用遗留文件。

### 1.5.48　同一批工程尽量一次处理

有独立的《Logic 1.5.48 一次迁徙》工具包时，先读包内 00-给 Agent 读.md。这个包可用 Python 3.10 以上标准库离线处理多份 .logicx 或每包只有一份工程的 ZIP。目标为 Nuendo 或 Cubase 时，经授权在首次运行就指定 --target npr 或 --target cpr，工具会生成新工程并独立回读。未授权转出时省略 --target，仅检查结构。上述参数只用于独立包里的 run.py。使用普通安装版时沿用本节及第三节的 CLI 命令。

同一份里可以同时列出速度、区域静音、未确认的记录、媒体等问题。某份出错后继续其余输入。按份查本机记录，只有 checked 且列在 local_outputs 的文件可作为通过文件检查的输出。附加记录留在本机，不能算作已还原的演奏。未获宿主实测不要声称已试听或能够完全还原。已确认的冲突可用带指纹的本地核实文件重新处理，无需等待开发者回信。不要用诊断扫描找回的后续位置放行转出。

### 1.5.47　能读到后续区域时，先分清哪些内容可以转

先看 `summary`。能统计音符，不代表可以写工程。只用复测包时，直接按包内「00-给 Agent 读」操作。下一步取决于检查结果。

1. **区域静音有冲突**　用 `query` 查 `region`。按 `placement_position` 对应 `pending_region_mutes.position`，再核实轨道行、起点、长度。位置从 1 开始，不能把它当轨道号。没有独立依据时保持未知。
2. **遇到 `unresolved_fe` 或 `pending_prefix_count`**　只读检查。即使继续读到了后面的音符，也不能使用 `logic_review` 放行。前者的零值可能仍指向对象，后者可在区域的 `unresolved_prefix_type` 中查到类型。保留源工程，记录问题位置，不能据此判空轨。
3. **末尾有音符附加记录**　只有时长块、两条符合形状的附加记录和区域结束标记连续匹配时，才把这对末尾记录列为 `note_attachment`。转 CPR 或 NPR 会另存原数据。不能把它当成已还原的奏法或控制器。
4. **拿到 1.5.49 复测回包**　`updated.midi_payload` 只核对已识别的 MIDI 事件体。`events_held` 是有疑问、未参加编码的区域内事件。与 `events_checked` 相加，再和区域内计数核对。区域前后的事件另计。媒体文件头通过也不能替代目标工程回读和宿主试听。

### 1.5.46　先读完能确认的内容，再处理有疑问的位置

先用 `summary`。看 `logic_arrangement` 里下表所列字段和 `transfer_ready`。遇到问题先把可确认的部分查清。只做诊断时到这里即可，不要求制作人逐条操作。用专用复测包时按包内说明操作，只交还脱敏 ZIP。

| 读取结果 | 对迁徙的影响 |
|---|---|
| `unknown_initial_tempo` | 首个速度点之前的速度未知。能看拍点，绝对秒数为空。不能把后面的第一个速度搬到开头。 |
| `pending_region_mutes` | 同一处的两份静音标记不一致，区域静音值为空。按位置编号和轨道行号核对原工程。不能直接当成开启或静音。 |
| `pending_fe` | 边界明确的 0xfe 记录允许继续向后检查，写入前仍要核实用途。若出现 `unresolved_fe`、`fe_reference_conflicts`、`blocked` 或其他未知结构，停止转出。 |
| `raw_note`、`before_region_note`、`visible_note`、`after_region_note` | 分别统计原始音符、区域前、区域内、区域后。CC、弯音和程序切换也按此分组。要核对裁切范围，不能用数量直接下丢音结论。 |
| `other_0x51` | 转为 CPR 或 NPR 时将未解码的 0x51 原始块写入本地的 `Logic附加记录.json`，不转换为音符。不要把文件加入反馈包。 |

**只有能核对到源工程事实时，才用桌面 CLI 的 `logic_review`。** 对 `transfer` 和 `logic.verify_transfer` 传同一份核对项。仅支持 .logicx 到 CPR 或 NPR。使用这次源工程 `summary` 返回的 `source_sha256`。每一项都必须有依据，未涉及的键省略。适用的核对项要一次填全。工程变动后重新读取，不能照搬旧核对项。

下例演示输入结构，数字来自合成测试，禁止套用。

```json
{
  "logic_review": {
    "source_sha256": "换成本次实际源指纹",
    "initial_bpm": 113.25,
    "region_mutes": [{"position": 1, "muted": true}],
    "non_media_positions": [4]
  }
}
```

`initial_bpm` 只用于已确认从起点到第一处速度变化之前保持同一速度的情况。若有其他变速或无法确认，停止。`region_mutes` 中的 position 指编排位置编号（从 1 开始），只针对双方标记冲突的区域。`non_media_positions` 只允许已逐项查明不对应任何音频或 MIDI 片段的特定 0xfe 记录。单凭下一条边界、记录编号、没有波形或听不到声音，均不能确认。没有独立证据时保留原件，不转出。

核对后转出仍为部分迁徙。检查 `logic_transfer.partial_reasons` 和 `logic_transfer.unmapped_records`，保留本地附加记录。文件回读、宿主重开和试听分别记录。

### 遇到速度、0x70 或漏轨提示时

先看 summary 和 logic_arrangement。只读结果能列出前半段时，仍要检查 blocked 和 transfer_ready，再决定能否转出。

| 看到的情况 | Agent 接下来怎么做 |
|---|---|
| 速度与时间锚点不一致 | 读取器会核对整张速度图。anchor_units_per_second 显示计时单位，2000 和 2400 都可能有效。单个速度点没有足够间隔，结果为 null。不要为消除报错修改 BPM。 |
| 某个区域报 0x70 | 只接受符合已知和弦标记及后续记录结构的组合。遇到其他类型保留原件并停止。不要改成普通音符。 |
| 有 score_chord 或 note_attachment | 仅可按第三节转 CPR 或 NPR。核对转换结果中的 logic_transfer.unmapped_records 和输出目录内的 `Logic附加记录.json`。它保存源记录供本地复核，未写成目标和弦轨或演奏参数。交付时说明缺项，禁止把这个文件装进反馈包。 |
| blocked 或仍提示防漏轨 | 记录停在哪个位置。不要只迁徙读到的前半段，也不要把未知记录当空轨跳过。 |
| 收到“同工程核对”专用包 | 按专用包内的 `00-给 Agent 读.md` 使用原来的故障工程。只回传脱敏结果 ZIP。不要附上工程、媒体、附加记录或本机路径。 |

本版对 94 字节轨道行的 d009 编排使用和 d109 相同的只读核对。轨序、通道和主输出都必须能对应。93 字节的旧布局仍沿用原有能力。下文提到 d109 读取和转出时，也适用于通过这些核对的 94 字节 d009 编排。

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

用 1.5.54 桌面 CLI 的 `--project-api -`，逐条发送 JSON。把示例路径换成本机绝对路径。只处理已保存的副本，不需要接通实时 MIDI。仅做合成自检时见第一节。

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
