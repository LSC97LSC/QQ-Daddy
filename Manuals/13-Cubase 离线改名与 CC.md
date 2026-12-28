# Cubase 和 Nuendo 离线改名与 CC

新增轨道请[核对登记表](04-已有工程离线操作.md#新增轨道时核对登记表)和 `registry_check`。新增音频轨再看 `mixer_check`，确认实际电平和路由。纯改名不会新增登记。

遇到带离线处理记录的工程，另读[处理历史与媒体核验](04-已有工程离线操作.md#有离线处理历史的片段)。在同目录另存，核对 `media_check` 后继续验证实际媒体与重开结果。

**改已有 CPR / NPR 前先读[第 04 篇「只改授权内容」](04-已有工程离线操作.md#只改授权内容)。** 即使只改一个名字或一个 CC，也要检查未改轨道和媒体。 如有未知差异或缺少必要的宿主重开验证，停止交付。

这份指南让第一次使用 QQ Daddy 的 Agent 能在不启动宿主的情况下，读取已保存的 CPR / NPR，按轨道 ID 另存改名，创建、追加和核对 MIDI CC。适用于 1.5.16 起的完整版和 Lite。只收到资料时先等音乐人说明目标。

已有乐器轨要增加 MIDI 片段、向片段中写音符，或要比较工程转换前后的事件数量，请读[第 14 篇 · 已有轨道写 MIDI 与工程自检](14-Cubase%20MIDI%20片段与诊断.md)。`cpr_parts.py` 用合成工程练习，`project_check.py` 只输出汇总报告。 如果有完整参考，见第 14 篇第 5 节。用 `cpr_restore_cc.py` 先做只读检查，分清事件通道与实际输出。 已有部分 CC 或片段切分不同，读第 14 篇第 6 节。用 `cpr_restore_cc.py --demo-merge "多片段练习01"` 自测，`--missing-only` 对应 `mode=missing_only`。先检查，冲突即停，只向新副本补缺。

## 1　第一步该做什么

- **手上已有工程。** 解压整个包，进入解压目录，执行 `python cpr_quickstart.py --source "工程.cpr"`。这条命令只读。成功会返回路径、`summary.source_sha256`、`summary.counts`、`summary.gap_count` 和 `tracks`。展开 `children` 看文件夹内的轨道。未保存的修改不在文件中。
- **先学会调用。** 执行 `python cpr_quickstart.py --demo "第一次练习"`。给它一个还不存在的目录。会写入三个小工程和六份可复用的请求 JSON。无需音源、音频文件、MCP、MIDI Remote、loopMIDI、屏幕录制或辅助功能权限。
- **收到 `Configure the MIDI Remote adapter first`。** 先核对任务。文件改名、音符、CC 和模板新建可继续走下文的文件命令。只有明确需要操作当前打开的工程，才检查实时连接。需要原生缩混时看第 6 节。

使用 Python 3.10 以上版本，Mac 将 `python` 换成 `python3`。找不到程序或版本不符时，在命令最后加 `--cli "实际可执行文件的完整路径"`，不要选图形主程序。Windows 为安装目录或配套独立文件夹中的 `QQ Daddy CLI.exe`，Mac 通常是 `/Applications/QQ Daddy.app/Contents/MacOS/QQ Daddy CLI`，也检查个人 Applications 文件夹。若 Agent 只有聊天权限，应直说尚未运行，提供可执行请求，不能虚构回读。

**验收练习。** `01.cpr` 有两条同名轨，只把其中的 MIDI 轨改名得到 `02.cpr`，再插入一个 CC 得到 `03.cpr`。预期 `verified=true`、`renamed=1`、`notes=1`、`cc=5`、`source_unchanged=true`。`host_playback_verified=false` 表示只做了文件回读。`request-01.json` 至 `request-06.json` 对应实际调用，重做时用新目录，旧目标已存在不能复写。

## 2　不用 Python 也能读，所有写入都用新文件

每次向本机 CLI 的 `--project-api -` 传一个 UTF-8 JSON 对象，或用 `--project-api 请求.json`。下列示例逐个运行，把路径、ID、指纹和原值替换成刚读取的值。Windows 路径可写 `D:/Music/A.cpr`，Mac 用绝对路径。返回非零状态或 `error` 就停止该次写入。不要把几段 JSON 拼成数组传入。

```json
{"op":"summary","source":"D:/Music/A.cpr"}
```
```json
{"op":"track_tree","source":"D:/Music/A.cpr"}
```
```json
{"op":"query","source":"D:/Music/A.cpr","kind":"cc","limit":100}
```

对照每次的 `source_sha256`。`next_offset` 有下一页时传入 `offset` 读完，变更后重新查询。`gap_count` 非零先通过 `gaps` 查明哪些对象没读全。匹配时同时使用文件夹路径、轨道类型和 ID，同名不能取第一条。只查名字时可单独用 `track_tree`，它和事件解析有不同的检查。缺一个入口不代表其他入口都失败。

## 3　已有轨道改名

用 `track_tree` 里的原 ID 和旧名。这里假设同名的第二条轨实际是 `t3`。不要把 `track-3`、混音台索引或槽位号当成 `t3`。

```json
{"op":"rename_tracks","source":"D:/Music/A.cpr","source_sha256":"替换为A的完整指纹","destination":"D:/Music/B.cpr","changes":[{"id":"t3","expect":"Demo","name":"控制示例"}]}
```

只传要改的轨，支持能确认主名称的普通音频轨、MIDI 轨、乐器轨和文件夹。编组、系统轨、总线、剪辑名、素材名和另取名的输出不可类推。要调整顺序或文件夹结构才用 `arrange_tracks` 的完整树。重排前按[第 04 篇「录音工程整理」](04-已有工程离线操作.md)核对首个 MIDI Part 的共享声明和保留轨道。省略已有轨道不能删轨。不要对整份二进制文件做文本替换。

检查 `result.verified`、`result.renamed`、`result.sha256`。重新读 B 的树，核对目标、同名的其他轨、父级和顺序。如果只需改名，到这里停止。1.5.15 及以前不能照此命令改普通轨，换用匹配的新版 CLI 和 ZIP。

## 4　CC 有三种写法，时间单位不同

| 任务 | 入口 | 时间 |
|---|---|---|
| 新建 MIDI 轨或从模板新建乐器轨 | `create_project` 的轨内 `cc` | `start` 为工程起点起算的秒数 |
| 向已有 MIDI Part 加点 | `add_cc` | `start_tick` 为工程绝对 tick，480 tick 为一个四分音符 |
| 调整已经存在的点 | `apply` | 定位事件 ID，按本行 `writable` 决定能改的字段 |

**新建。** 下面创建普通 MIDI 轨。允许只有 CC。通道 `channel` 为 1 至 16，缺省为 1。`controller` 和 `value` 均为 0 至 127 的整数。CC1、11、58、64 用同一结构。是否发声、控制何种参数由音源和映射决定。

```json
{"op":"create_project","destination":"D:/Music/New.cpr","bpm":120,"tracks":[{"type":"midi","name":"Test","notes":[{"start":0.1,"duration":1.0,"pitch":60,"channel":3}],"cc":[{"start":0,"controller":1,"channel":3,"value":70},{"start":0.25,"controller":11,"channel":3,"value":72}]}]}
```

**带音源新建。** 用 `track_tree` 和 `instrument.list` 在可合法使用的已保存模板中确认一条名称唯一、已载入音色的乐器轨。在上例的轨内将 `type` 改为 `instrument`，补入 `"template_project":"D:/Music/Template.cpr","template_track":"实读的轨名"`。不能把 `plugin_path` 当模板。对输出重新读 `instrument.list`、`note` 和 `cc`。新建得到的是一个新工程。要保留原工程的编组、路由和混音，直接处理副本。详见 [03-Cubase 离线音源与效果器.md](03-Cubase%20离线音源与效果器.md)。

**追加。** 对 B 查 `kind="note"` 或 `kind="cc"`，以目标 Part 内的一条记录为准。例如 `t3/e0/2` 只去掉最后一段得到 `t3/e0`。本例假定第 480 tick 在此 Part 内并且该位置没有同通道同控制器事件。变速工程使用实际节拍位置，不用首段 BPM 推算全曲。

```json
{"op":"add_cc","source":"D:/Music/B.cpr","source_sha256":"替换为B的完整指纹","destination":"D:/Music/C.cpr","part_id":"t3/e0","cc":[{"start_tick":480,"controller":11,"value":96,"channel":3}]}
```

只支持可识别、非空、独立、以音乐时间为基准的 MIDI 或乐器 Part。位置须在起点及以后、终点之前。已有相同通道、控制器和时间的点时，应修改原点。共享、空白、未识别的 Part 先停止。不要自动解除共享、覆盖整段或假定可以任意复制完整 Part。核对 `result.added_cc`、`events_before`、`events_after`，对 C 重查。插入后可能重新编号。

**改已有点。** 先重新查 C。仅当下例 ID 是目标点，`writable` 含 `value` 且原值确为 96 时，才能这样写。

```json
{"op":"apply","source":"D:/Music/C.cpr","source_sha256":"替换为C的完整指纹","destination":"D:/Music/D.cpr","changes":[{"id":"t3/e0/4","parameter":"value","expect":96,"value":80}]}
```

最后从 D 回读目标值、通道、时间和原有点。确认未改音符、其他轨和原文件。不要自行假定能新增任意自动化点、Marker、Chord、Video、Expression Map、侧链、多输出路由或向任意空槽装效果器。先查实际支持的接口和字段，缺口写明。

## 5　跨格式和报错定位

1. 要保留已有细节，先用原生 CPR / NPR 副本。要交换时，可用 QQ Daddy 的 `transfer` 验证 CPR、NPR、标准 MIDI 和 DAWproject 之间可识别的 7 位 CC。对照 `midi_cc`、`cc_by_controller`、`cc_skipped` 以及警告。仅核对总数不够，还要逐轨比较通道、控制器、值、起止 tick 和关键位置。量化或时间换算会有误差。
2. 分开记录源 CPR、QQ Daddy 转出、QQ Daddy 读回、Cubase 自己导入并保存的 CPR 四个阶段。先定位差异在哪一步。QQ Daddy 读回成功不证明另一款宿主导入一致。任意自动化曲线、14 位或厂商专属表达数据仍需分项核对。
3. `0xce` 或其他文本解码异常时，记录操作名、版本、最小复现请求以及能否单独读取轨道树。查看 `summary.escaped_channel_text`。通道文本出现转义时保留原字节，不猜中文、不全局转码。不能从一条解码错误推断 CC 已丢失。
4. `Unknown warp scale fields` 表示某段伸缩对象结构未被确认。部分结构可以原样保留。遇到拒绝时保留原件，记录出错操作和完整错误，尽量用剔除私密素材后仍能复现的最小工程排查。不要删除 Warp 或绕过校验交付。

## 6　把试听、实时控制和交付分开

- **独立试听。** 本地 MCP 也有离线工具。`render_sources → render_chain → render_segment → listen_render → release_render`。检查 `fidelity`、实际插件顺序和警告。单轨 `saved` 试听无法证明 VariAudio、AudioWarp、自动化、效果器发送和返回、侧链、编组或总线完整生效。不能静默换成 `dry`。
- **实时操作。** 用户明确要求操作正在运行的工程时再配置。Cubase 14 和 15 都要核对所选宿主、对应脚本、双向端口和连接回执。能读不等于能写，14 的映射能力不可直接套用到 15，先读本机公布的能力。已配置 MCP 时还可调用 `project_track_tree`、`project_rename_tracks` 和 `project_add_cc` 操作磁盘副本，这三项不需要实时连接。
- **交付宿主声音。** 要保留宿主的局部修音或伸缩，参考 [12-Cubase 就地渲染.md](12-Cubase%20就地渲染.md)。完整总线用 [10-Cubase 二次缩混与验收.md](10-Cubase%20二次缩混与验收.md)，确认实际输出、范围和新文件，再解码对照。未经宿主验证，明确写“已回读文件，未验证宿主播放”。

回报时用一句话说清源版本、操作的轨道或 Part、输出文件、读回结果和仍待验证的部分。
