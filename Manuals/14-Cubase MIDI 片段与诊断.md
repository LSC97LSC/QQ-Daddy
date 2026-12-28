# 14　Cubase 与 Nuendo · 在已有轨道写 MIDI，定位迁徙差异

**改已有 CPR / NPR 前先读[第 04 篇「只改授权内容」](04-已有工程离线操作.md#只改授权内容)。** MIDI 数量一致仍要逐轨核对事件、共享声明和未改的音频引用。 如有未知差异或缺少必要的宿主重开验证，停止交付。

如果鼓轨、MIDI 轨或乐器轨读到 Pattern，请先看 [第 16 篇 B](16-REAPER%20渲染与%20Cubase%20Pattern.md)。用 `query` 的 `kind=pattern` 查位置，独立核对普通音符与尚未展开的步进。

这份指南让第一次接手的 Agent 在已有乐器轨或 MIDI 轨上写入、复制或移动片段，保留原工程，并在迁徙结果不一致时查清差异出现在哪一步。适用于本包对应的 QQ Daddy 完整版或 Lite 的已保存 CPR / NPR。处理磁盘文件，不启动宿主，不需要 MIDI Remote、loopMIDI、桌面访问或实时连接。只收到资料时先等音乐人说明目标。

## 先选一条路

**整轨删除、重排和跨工程移轨先读[第 04 篇「录音工程整理」](04-已有工程离线操作.md)。** 查清首个 MIDI Part 的共享声明，再决定能否操作。逐轨核对禁用和隐藏的备份轨、和弦轨，片段编辑示例不能用于整轨删除。

| 音乐人要做什么 | 第一步 | 成功的依据 |
|---|---|---|
| 先验证这台电脑能用 | 在解压目录运行 `python cpr_parts.py --demo "新的片段练习"` | 返回 `verified=true`、2 个片段、4 个音符、4 个 CC |
| 往已有乐器轨写音符 | `python cpr_parts.py --source "原工程.cpr"` 只读列出轨道和片段 | 找到指定的轨道和时间范围，按下表选操作 |
| 已有部分 CC，或片段被拆开、合并 | 见第 6 节。先用 `python cpr_restore_cc.py --demo-merge "多片段练习01"` 验证，再用 `--missing-only` 只读检查 | 保护已有点。发现冲突时整次停止，只向新文件写入 |
| 迁徙后丢了 CC，或再次导出通道变了 | 见第 5 节。先用 `python cpr_restore_cc.py --demo "CC练习01"` 学会判断，再只读检查目标与参考 | 事件写回与轨道输出分别验收。保留原文件和音源路由 |
| 检查交流工程里的音符或 CC 为什么变少 | `python project_check.py --source "转出前.cpr" --compare-to "转出后.dawproject" --report "对照01.json"` | 两份读取状态、数量和差值。只提供一份时省略 `--compare-to` |
| 新建整个工程、改轨名、改一个已有 CC 值 | 参阅[第 13 篇](13-Cubase%20离线改名与%20CC.md) | 新建使用 `create_project`，现有点用 `query` 确认 `writable` 后再 `apply` |

脚本使用 Python 3.10+，Mac 通常用 `python3`。有多个版本时追加 `--cli "QQ Daddy CLI 的绝对路径"`。片段练习要求 CLI 和 ZIP 版本一致。练习目录必须尚不存在。无需音源或录音。保留练习中的 00.cpr 到 04.cpr 及 11 份请求，下一步可直接参照 request-03、05、07、09 的字段。只替换自己已查到的值。

## 1　先读磁盘上的最新保存版

没有 Python 时，直接启动 `QQ Daddy CLI`，参数为 `--project-api -`，把下面每个 JSON 单独作为 UTF-8 标准输入发送。示例中的路径一律换成本机绝对路径。若作品正在修改，先和音乐人核实保存版是否就是要处理的版本。

```json
{"op":"midi_parts","source":"D:/Music/A.cpr"}
```

取本次返回的 `source_sha256`，在 `tracks` 中核对 `track_id`、`name`、`type` 和位置。同名时另读 `track_tree` 核对文件夹和顺序。`parts:[]` 只表示这次没有列出可识别的普通 MIDI Part。先核对读取范围、`patterns` 和 `query` 的 `kind=pattern`，再查 `gaps`、`unavailable` 和未展开的步进。不能据此判空或删轨，存在未解析内容就停下来核实。`write_preflight_done=false` 表示只完成盘点。`events` 包括其他 MIDI 事件，需要明细时用 `query` 分别读 `kind=note`、`kind=cc`，注意翻页。不要把音源实例 ID、实时通道编号当成轨道 ID。

## 2　按目标选操作，写到原目录里的新文件

每次 `edit_midi_parts` 只做一个操作。`source`、`source_sha256`、`destination`、目标 `track_id` 和目标原名 `expect_name` 必填。后缀与原件相同。跨轨复制时 `part_id` 指源片段，`track_id` 和 `expect_name` 指接收轨道。只能在同一工程内操作，复制到另一条轨道后用接收轨道原有的音源与混音设置播放。

| action | 什么时候用 | 还要传的字段 |
|---|---|---|
| `create` | 空轨或原有片段之间有空白 | `name`、`start_tick`、`length_ticks`，`notes` 或 `cc` 至少有一个事件 |
| `insert` | 在一个已有独立片段里加音符或 CC | `part_id`，另传 `notes` 或 `cc`。片段位置与长度不变 |
| `copy` | 整段复制，源片段仍保留 | `part_id` 和目标 `start_tick` |
| `move` | 整段挪到新位置或另一轨 | `part_id` 和目标 `start_tick`。另存的工程里源位置不再有该片段 |

**所有 start_tick 都从工程零点起算。** 每个四分音符 480 tick。以零点开始的 4/4 为例，第 2 小节起点是 1920，在该小节第 2 拍插入就填 2400。拍号、预备小节或显示偏移不同，先核实实际工程坐标。这里的单位与 `create_project` 的秒不同。通道填 1 到 16，音高 0 到 127，力度 1 到 127。普通 7 位控制器和值均为 0 到 127，CC1、11、58、64 按编号写入，具体声音由音源映射决定。

**例一**　若 t2 是刚读到的目标空轨，在第 2 小节创建一个片段。

```json
{"op":"edit_midi_parts","action":"create","source":"D:/Music/A.cpr","source_sha256":"替换为A的指纹","destination":"D:/Music/B.cpr","track_id":"t2","expect_name":"Demo","name":"Part A","start_tick":1920,"length_ticks":1920,"notes":[{"start_tick":1920,"duration_ticks":240,"pitch":60,"velocity":80,"channel":1}],"cc":[{"start_tick":1920,"controller":1,"value":80,"channel":1}]}
```

**例二**　重新读取 B，确认 t2/e0 是刚才的片段，再往里面加一个音符。

```json
{"op":"edit_midi_parts","action":"insert","source":"D:/Music/B.cpr","source_sha256":"替换为B的指纹","destination":"D:/Music/C.cpr","track_id":"t2","expect_name":"Demo","part_id":"t2/e0","notes":[{"start_tick":2400,"duration_ticks":120,"pitch":62,"velocity":90,"channel":2}]}
```

**例三**　重新读取 C，确认另一个同名目标轨 t3 有足够的空白，再复制过去。若要移走原段，只把 action 换成 move，另用新文件名。

```json
{"op":"edit_midi_parts","action":"copy","source":"D:/Music/C.cpr","source_sha256":"替换为C的指纹","destination":"D:/Music/D.cpr","track_id":"t3","expect_name":"Demo","part_id":"t2/e0","start_tick":3840}
```

## 3　确认写入结果，再决定能否交付

1. 读取 `result.verified`、`inverse_arrangement_verified`、`sha256`、`part_id`。程序重读副本，在内存中撤销本次改动并逐字节比对编排区。旧格式若有已识别的 MIDI 长度修复，另看 `repaired_midi_lengths`。
2. 对新文件再调用 `midi_parts`、`query`，核对新指纹、目标与其他轨、音符起止、CC 的控制器、值与通道。移动和重排可能改变 ID。下一次请求从新文件重新取 ID 和指纹。
3. `host_playback_verified=false` 表示还没有验证宿主回放。涉及音源状态、表达映射、发送、自动化、VariAudio、AudioWarp 或总输出时，分别做宿主重开、保存及实际听音。独立试听的范围见[第 04 篇](04-已有工程离线操作.md)。

**遇到拒绝时保留原件。** 新片段要在轨长之内，与其余片段不重叠。已有片段内添加选 insert，同一时刻、通道和音高或控制器的重复点会被拦截。插入的音符不能越过片段末端。共享引用、带剪口偏移、空片段、非音乐时基或未知对象结构，先让用户在宿主中准备独立的普通片段并另存。不要擅自删除原有事件、清除 Warp 或把其他工程替换成空模板。

## 4　网友反馈如何定位

只读 `diagnose_project` 接受一个 `source` 和可选的 `compare_to`，支持本地 CPR、NPR、MID / MIDI、DAWproject。可选的离线 MCP 工具为 `project_midi_parts`、`project_edit_midi_parts`、`project_diagnose`，参数与对应 CLI 请求相同，省略 `op`。不要求实时桥。

```json
{"op":"diagnose_project","source":"D:/Music/A.cpr","compare_to":"D:/Music/B.dawproject"}
```

- 假设 A 为原件、B 为交换文件、C 为宿主重新导入后另存的工程。分别比较 A→B 与 B→C。Cubase 14 和 15 分别另存并标注版本。只有 A 和 B 时，无法判断宿主导入表现。
- `read` 表示此次计数可读，`partial` 表示有跳过项或警告，`unavailable` 和 `null` 表示未知。`gap_count` 不适用时也是 null。`issues` 包含已识别的问题类别和次数。布局回读不等于宿主已经验证。
- `observed_delta` 是后一份减前一份。`counts_differ` 要看哪一类变了、有没有本来就预期的编辑。`counts_match_only` 只说明所统计的数量相同。`incomplete` 和 `unknown` 不支持下结论。要核实内容必须逐轨对照事件和时间。
- `project_check.py` 可单独交给旧版用户。`mode=summary_only` 仅统计旧 CLI 能读取的音符、CC 总数和缺口，缺少分类或无法读取时保留未知。没有必要先配置实时连接。
- 自检报告不含曲名、路径、轨道名、指纹、音高、事件时间或音频。需要反馈时，由音乐人检查后自行分享生成的 JSON 和宿主版本、执行过的步骤、预期差异。脚本不会自动上传。不要转发原工程、原始请求、轨道清单或完整报错日志。

## 5　迁徙后 CC 消失，或音符不再走原通道

**先定位丢失的环节。** 只处理音乐人指定的文件。对照第 4 节，把原件、交换文件、宿主导入后另存的工程分清。不能把读取失败当作零。先确认参考里确实有目标 CC，并核对速度图、小节起点和时间范围。没有可靠参考，就不猜曲线。

| 你拿到了什么 | 下一步 |
|---|---|
| 可靠的 DAWproject，希望新建 CPR 或 NPR | 用 `transfer` 直接转出新工程，检查 `midi_parts` 和 `query`。原样保留交换文件。若已满足需求，不用再补一次 |
| 已配好音源的 CPR / NPR，音符在，某轨 CC 全没了 | 保留它做目标。用带有相同音符和完整 CC 的独立 CPR / NPR 作参考。按下方先检查再另存 |
| 只有一部分 CC 缺失，目标已有 CC | 先按第 6 节只补缺失点。若有意修改已有值，改看第 13 篇 |
| 文件内事件正确，弹出来的声音或再次导出的 MIDI 不对 | 先查输出通道、音源接收通道和导出选项，不重复插入 CC |

### 5.1　先用合成练习跑一次

在解压目录运行 `python cpr_restore_cc.py --demo "CC练习01"`。要求本机有同版 QQ Daddy CLI。Mac 使用 `python3`。需要时追加 `--cli "CLI的绝对路径"`。没有本地执行权限就只给出请求，不声称跑过。

脚本新建文件夹并生成目标、参考和补回副本，无需音乐人提供作品。预期 `verified=true`、`added_cc=1`、`note_channels_changed=1`，同时有 `fixed_override` 警告。练习故意让事件在通道 16、轨道输出固定在通道 1。此时文件写入正确，宿主导出仍可能把事件送到 1。不要自行改用户的音源接收设置。

### 5.2　使用音乐人指定的副本

1. 目标是已保存、缺 CC 的工程。参考必须是另一份完整可读的 CPR / NPR。若只有 DAWproject，可先在新目录执行下例，将返回的 `result.project` 用作参考。先核对转换报告及所需事件。原始 MIDI 或 DAWproject 不能直接当作 `--reference`。
2. 两份工程各跑一次 `python cpr_parts.py --source "文件路径"`。拿当前 `track_id` 与原名，不按轨序猜。以下路径和 ID 都是示例。
3. 先看检查结果中的 `added_cc`、`note_channels_changed`、`output_review_tracks`。只有确实需要恢复事件通道时，两次命令才都加 `--restore-channels`。否则通道不同会中止。只有需要补回的全部 MIDI / 乐器轨都一一对应、无重名且音乐人要求全部处理，才可把 `--pair` 换成 `--all-matching`。也可以重复传多个 `--pair`。
4. 核准后在相同请求上加 `--check-id` 和 `--save-as`。新文件与目标同目录同格式。任一文件改变都要重新检查。校验码只用于本机复核，不能当作用户授权。

```json
{"op":"transfer","source":"D:/Music/B.dawproject","format":"cpr","output_dir":"D:/Music/Ref"}
```

```text
python cpr_restore_cc.py --target "D:/Music/已有.cpr" --reference "D:/Music/参考.cpr" --pair t2=t3
python cpr_restore_cc.py --target "D:/Music/已有.cpr" --reference "D:/Music/参考.cpr" --pair t2=t3 --check-id "上一步返回的check_id" --save-as "D:/Music/已有-补回.cpr"
```

也可把下例通过标准输入交给 `QQ Daddy CLI --project-api -`。两个指纹取自各自最新的 `midi_parts.source_sha256`。`action=check` 不传目标路径，预期 `result.can_apply=true` 且 `written=false`。保存时仅把 `action` 改为 `save` 并增加 `destination`。离线 MCP 对应 `project_restore_midi_cc`，参数去掉 `op`。全程不用接 MIDI Remote。

```json
{"op":"restore_midi_cc","action":"check","source":"D:/Music/已有.cpr","source_sha256":"替换为目标指纹","reference":"D:/Music/参考.cpr","reference_sha256":"替换为参考指纹","targets":[{"track_id":"t2","reference_track_id":"t3","expect_name":"两边完全一致的轨道名"}],"restore_channels":false}
```

**默认严格模式的边界**　每次明确指定 1 至 256 对轨道，最多补 10 万个 CC。每轨限一个非空、独立、无剪口偏移的普通音乐时间片段。目标只能有音符，参考只能有音符与 CC。音符的绝对起止、音高和力度必须唯一匹配，参考 CC 要在目标范围内。重复、歧义、其他事件、旧指纹或已有目标路径都应停下。不会重建音源、插入或路由。CC 按 7 位控制点补回，有原生细分值时一并保留，不承诺还原其他控制协议或自动化。

### 5.3　逐层验收

- **文件内**　要看到 `verified=true` 和 `inverse_arrangement_verified=true`。重新查新文件的 `midi_parts`、`query`，逐轨对照音符、CC 编号、值、时间、通道，以及其他轨道。`verified` 只确认文件。不要把含路径、轨名或指纹的结果直接发给第三方。
- **轨道输出**　`output_mode=fixed` 的 `output_channel` 为 1–16。`any` 表示按事件通道输出。`unknown` 表示尚未读到可靠的路由，例如乐器轨。后两者的 `output_channel` 都是 null，不能按 1 解释。`output_check=fixed_override` 表示有事件会被固定输出覆盖。`unknown` 要在宿主核实。`consistent` 也不能证明音源收到了信号。
- **宿主**　只有需要且获准时，才用副本在宿主另存、重新导出 MIDI，核对每一轨的通道、时间、CC 和音符。需要听感验收时再核对音源和实际输出。若用户需要保持乐器轨原音色，保留原路由，可另外交付直转的普通 MIDI 轨工程供交换。
- **1.5.18 宿主对照**　Windows Cubase Pro 14.0.41 在一套合成 DAWproject 上原生导入保留了 2,856 个音符，但没有带入 6,872 个 CC。用 QQ Daddy 直转为 CPR，再在同一宿主另存并导出 MIDI，逐轨核对一致。另一路给已导入的乐器轨补回后，宿主另存的 CPR 内事件正确，但再导出的 MIDI 通道仍被原路由覆盖。该样例不能代表其他宿主、版本和工程。

## 6　目标已经有 CC，或两份工程的片段切法不同

**用法**　把音乐人已调好音源的工程作为目标，把保留了控制点的另一份同曲 CPR / NPR 作为参考。只向新副本补缺失的点。已有点、轨道输出和音源设置保留。全部工作可在本机离线完成。请 Agent 自己执行下面的检查，音乐人只需说明文件和范围。

### 6.1　先在解压目录跑通一次

用同版 QQ Daddy CLI。Windows 在终端运行下行。macOS 将 `python` 换成 `python3`。找不到 CLI 时追加 `--cli "同版CLI可执行文件的完整路径"`，不要把 .app 文件夹当成可执行文件。

```text
python cpr_restore_cc.py --demo-merge "多片段练习01"
```

这条命令会在未使用的新目录里造两份合成工程。目标 `Target.cpr` 有两段，参考 `Reference.cpr` 只有一段。练习自动检查、另存 `Merged.cpr`、回读再检查。两边各有一个相同的点，目标还独有一个 CC7。预期 `existing_cc=2`、`matching_cc=1`、`target_only_cc=1`、`added_cc=3`、`changed_parts=2`。结果共 5 个点，`verified=true`、`inputs_unchanged=true`、`repeat_check=nothing_missing`。数字不符先查 CLI 版本和原始错误，别拿用户工程练习。

### 6.2　选择范围，只读检查

1. 先确认来源和方向。`--target` 放要保留的工程，`--reference` 放带原始 CC 的参考。若只有 DAWproject，见 5.2，先直转为独立参考并确认 CC。若没有可信参考、两边速度图或音乐起点不一致，先停下，不猜缺失曲线。
2. 对两份工程分别运行 `python cpr_parts.py --source "文件的路径"`。用本次报告中的轨道名、轨道 ID、片段 ID 和时间范围确认目标。下面用 t2 和 t4 举例，请替换。两边的原轨名必须一致。不得因为序号相近就配对。
3. 整条轨需要恢复时用 `--pair`。两边可一段对多段、多段对一段。按工程绝对 tick 和音符核对，不按片段名字配对。只允许修指定片段时用 `--part` 明确一对一。它们内部的音符必须完整对应。两种命令选一条。可重复同一种选项。不要为了绕过冲突自行扩大范围。

```text
python cpr_restore_cc.py --target "已有.cpr" --reference "参考.cpr" --missing-only --pair t2=t4
python cpr_restore_cc.py --target "已有.cpr" --reference "参考.cpr" --missing-only --part t2/e1=t4/e0
```

`--all-matching` 仅用于明确要求全部轨道、两边名称集合相同且无重名。默认不改音符通道。只有音乐人确实需要恢复音符事件通道时，检查和保存两步都加 `--restore-channels`。该参数不改已有 CC 的通道或轨道输出。

| 检查结果 | Agent 下一步 |
|---|---|
| `reason=ready`、`can_apply=true`、`written=false` | 逐轨核对 `existing_cc`、`matching_cc`、`target_only_cc`、`added_cc`、`changed_parts`、`note_channels_changed` 和 `output_review_tracks`。`tracks[].changes` 最多列前 16 个变化片段，`changes_truncated=true` 时再分片核查 |
| `nothing_missing` | 已无需要补的点。没有 `check_id`，不生成文件，不反复插入 |
| `conflict` | 整个请求停止。查看 `conflicting_cc`、`tracks[].conflicts` 和 `conflict_examples`。同位置值不同、疑似换了通道、疑似挪了点分别是 `different_value`、`possible_channel_change`、`possible_moved_point`。不要用 `candidate_cc` 当作已写入数量 |
| 命令直接报错 | 报告报错中的对应轨道或片段。先检查两边音符及通道、片段重叠、共享片段、剪口偏移、歧义、其他类型事件、片段间空隙和指纹。不要清空已有 CC 重试 |

### 6.3　另存，核对每个结果

只有上一步允许写入且改动符合委托时，复用完全相同的输入、范围和选项，追加刚取得的 `--check-id` 与同目录、同格式、未占用的新路径。这里演示整轨请求。

```text
python cpr_restore_cc.py --target "已有.cpr" --reference "参考.cpr" --missing-only --pair t2=t4 --check-id "上一步返回的check_id" --save-as "已有-补缺.cpr"
```

要求 `written=true`、`verified=true`、`inverse_arrangement_verified=true`、`inputs_unchanged=true`、`track_output_changed=false`。以新文件为目标对同一参考再做一次只读检查，期望 `nothing_missing`。若有 `fixed_override` 或 `unknown`，单独说明轨道输出需在宿主核实。文件回读不证明音源实际收到了控制器，也不证明再次导出的 MIDI 已保留通道。

### 6.4　直接调用 CLI 或离线 MCP

`QQ Daddy CLI --project-api -` 通过标准输入接收下列 JSON。替换成真实绝对路径、两次 `midi_parts` 的最新指纹、原名和 ID。离线 MCP 工具为 `project_restore_midi_cc`，去掉 `op`。脚本提供的 `check_id` 不传给 API。检查 `result` 允许后，保持两个指纹和选择不变，将 `action` 改为 `save` 并增加 `destination`。只补指定片段时，在对应的轨道对象中增加 `"parts":[{"part_id":"t2/e1","reference_part_id":"t4/e0"}]`。

```json
{"op":"restore_midi_cc","mode":"missing_only","action":"check","source":"D:/Music/已有.cpr","source_sha256":"目标指纹","reference":"D:/Music/参考.cpr","reference_sha256":"参考指纹","targets":[{"track_id":"t2","reference_track_id":"t4","expect_name":"两边完全一致的轨道名"}],"restore_channels":false}
```

**匹配规则**　默认 `strict` 仍按第 5 节处理单片段全缺失。显式 `mode=missing_only` 每次最多 256 对轨道、每轨每侧最多 4,096 个选中片段、参考合计最多 10 万个 CC。每段需为独立、无重叠、无剪口偏移的普通音乐时间片段，含音符且仅有音符和 CC。以 480 PPQ 比较绝对起止、音高和力度，音符须一一对应。参考点和目标段必须有可核对的共同音符。点落在相邻片段分界时归后一段，落入空隙就停止。

同一绝对 tick、通道、控制器编号视为同一个点。7 位值相同就保留目标原有精度，查看 `tracks[].local_precision_kept`。目标独有的点保留。若同一通道和控制器已有独有点，同时参考又有待补点，可能是手动挪过位置，必须先核实。不要替音乐人决定用哪条曲线。
