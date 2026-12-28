# Cubase / Nuendo 全曲对拍，保持已录音频的位置

**改已有 CPR / NPR 前先读[第 04 篇「只改授权内容」](04-已有工程离线操作.md#只改授权内容)。** 改速度图时，列出获准变化的拍线与必须保持的事件位置。起点一致仍要检查音频内容、处理历史和实际引用。 如有未知差异或缺少必要的宿主重开验证，停止交付。

当音乐人说“把全曲节拍线对上伴奏，人声不要动”，用这份流程。目标有两项。第一，工程节拍线跟随确认过的拍点。第二，已录音频事件在工程里仍从原来的秒数开始。两项分别验收。若用户要音频跟着新速度一起移动、拉伸人声、修音或重排 MIDI，先明确任务边界。

**只有个别字抢拍、拖拍，或要修音时，先停在这里。** 转到 [07-Cubase AudioWarp 对轨与 VariAudio 修音.md](07-Cubase%20AudioWarp%20对轨与%20VariAudio%20修音.md)。整段偏移先核对事件起点。局部时间用 AudioWarp，音高用 VariAudio。`preserve_audio_absolute_seconds=true` 保护事件起点，`positions_verified=true` 只验证已检查的起点，无法证明片段内部时间、音高或实际回放正确。

## 第一次先在示例上跑通

解压整个 ZIP，进入有 `cpr_tempo.py` 的目录。使用 Python 3.10 或更高版本。下列命令在 macOS 用 `python3`，Windows 可换成 `python`。只需能运行 QQ Daddy CLI 和写入工程所在目录。已有工程必须先保存，无需启动 Cubase、MCP、loopMIDI 或挂插件。

```sh
python3 cpr_tempo.py inspect "TempoDemo.cpr"
python3 cpr_tempo.py analyze "tempo-click.wav" --out "proposal.json"
python3 cpr_tempo.py align "TempoDemo.cpr" --map "tempo-map.json" --out "TempoDemo-aligned.cpr"
python3 cpr_tempo.py verify "TempoDemo.cpr" "TempoDemo-aligned.cpr"
```

- 找不到 CLI 时，给 inspect、align、verify 逐条加 `--cli "/Applications/QQ Daddy.app/Contents/MacOS/QQ Daddy CLI"`，按实际安装位置改。Windows 示例为 `--cli "D:\Program Files\QQ Daddy\QQ Daddy CLI.exe"`。路径有空格要加引号。可用本版随附的 Windows 离线 CLI。分析普通 PCM WAV 可独立执行。
- 示例用合成节拍，前 8 拍为 120 BPM，后 8 拍为 96 BPM。应看到 4 个事件，含 3 个音乐时基和 1 个线性时基。示例速度图包含 3 个锚点和 2 个速度段。回读应显示 `checked_events=4`、`moved_count=0`、`positions_verified=true`。如重跑，给提案和新工程换新名字。
- 只用 `tempo-map.json` 核对这个示例。真实歌曲需要自己的锚点。原始分析报告 `proposal.json` 禁止直接传入 align。

## 换成用户的歌

1. 把 inspect 的路径换成用户**已保存的原件**。记录指纹、事件数量、`unknown_ids` 和 `gap_count`。有未知时基、blocking_gaps 或找不到音频时先排查。脚本单列混音通道、自动化或和声的读取缺口（other_gaps），这些项目不在音频起点验收范围内，交付时说明。源工程、音频素材和用户已有的副本都要保留。
2. 用全曲伴奏 WAV 跑 analyze。建议从工程 0 秒导出，保留开头静音。若 WAV 的第一个采样确实位于工程第 2.5 秒，附加 `--project-start-seconds 2.5`。有剪切、分段、偏移或拉伸时，直接读素材文件可能会得到错误的时间。已知大概速度可以加 `--bpm-hint 96`。
3. 阅读 `pulses_seconds` 与 `sections`。先确保音频为 2 秒至 60 分钟的单声道或双声道 WAV，优先用 16 或 24 位 PCM。检查开头、进歌、各速度段交界和结尾，对照强拍、拍号、半速或倍速候选。弱起、留白、切分和自由节奏会干扰判断。候选脉冲序号不能直接当成拍号或拍序。先从参考拍点或音乐人确认的信息确定锚点。拿不准时报告有疑问的具体时间，先留提案。
4. 新建 UTF-8 JSON，例如下面的数字来自示例。每拍为一个四分音符，beat 是从工程零点累计的拍数，seconds 是工程绝对秒数。第一点固定为 (0, 0)，两列都递增。4/4 中第 3 小节起点是第 8 拍。第 4 秒到第 9 秒走 8 拍，算出 96 BPM。开头有留白时保留零点，再标出后面的确定拍点。

```json
{"anchors":[{"beat":0,"seconds":0},{"beat":8,"seconds":4},{"beat":16,"seconds":9}]}
```

5. 用自己的 JSON 执行 align。输出须在原件同一目录、同一扩展名、使用新文件名。它将替换整张速度表，相邻锚点之间为恒速，最后一段速度延续到结尾。已有核准的完整阶梯表也可传 `{"tempos":[{"tick":0,"bpm":120},{"tick":3840,"bpm":96}]}`，每拍 480 tick。两种输入二选一。原曲有速度渐变时，先评估曲线能否转换，不能擅自简化。
6. 运行 verify 再比较原件与新工程。保留 align 的速度表回读、锚点偏差和两次文件指纹。verify 单独核对可读的音频事件，不能证明速度表对拍正确。汇报原件路径、新文件、总事件数、移动数、最大偏移秒数、出错的事件 ID、速度段数和待听位置。确认节拍线和伴奏吻合需要额外对照音乐，实际回放另验。

## 常见误判和处理

| 发现 | 下一步 |
|---|---|
| 查不到音频或报 unknown kind | 直接用 inspect。手写请求时 `query` 的 `kind` 用 `audio`，沿 `next_offset` 翻到 null。事件可能在第二页。 |
| 改速度后人声跑了 | 从原件重新 align。音乐时基用 `start_tick` 表示，改速度以后相同的 tick 会落在不同的秒数。线性时基的 `start_seconds` 保持原值。别用单个 BPM 换算全曲。 |
| 旧版报顺序越界 | 只在 1.5.4、1.5.5 的兼容路径上由脚本自动分轮写临时副本，每轮重新查相邻事件和指纹。无安全顺序就停下。不要反复向旧副本提交同一批修改。 |
| `gap_count` 非零、时基不明或轨道范围越界 | 先查 `gaps` 和事件 ID。核对轨道起点、终点、嵌套或共享事件及速度曲线。完整保留原件，必要时让用户在独立副本整理后再处理。 |
| 文件已存在、无权限、文件发生变化 | 换同目录新名字，核对目录写入权限，等保存完成后从 inspect 重新开始。不要覆盖旧文件或改系统全局权限。 |
| 返回位置合格但 `beat_grid_verified=false` | 位置合格只覆盖可读取的直接音频事件起点和相关可读属性。速度图与锚点吻合也不能自动确认主拍、音频内部拉伸、MIDI、自动化或宿主听感。 |

## 需要直接调用 1.5.6 时

将 JSON 交给 `QQ Daddy CLI --project-api -` 的标准输入。按顺序独立调用，用实际绝对路径和本次 summary 返回的指纹。先检查 summary 和音频分页，保护模式才会按实际存下的速度分段重新计算起点。

```json
{"op":"summary","source":"/Music/Score.cpr"}
{"op":"query","source":"/Music/Score.cpr","kind":"audio","limit":100,"offset":0}
{"op":"analyze_tempo","source":"/Music/Backing.wav","project_start_seconds":0}
{"op":"set_tempo_map","source":"/Music/Score.cpr","destination":"/Music/Score-02.cpr","source_sha256":"替换为原件指纹","preserve_audio_absolute_seconds":true,"anchors":[{"beat":0,"seconds":0},{"beat":8,"seconds":4},{"beat":16,"seconds":9}]}
```

原生 CLI 保留按拍位跟随的旧默认行为，所以直接调用时必须显式传保护开关。新版本 `query` 返回 `timebase` 和可用的 `position_limits`，单项调整请看相邻 ID。写入后查 `result.audio_timing` 的 `checked_events`、`moved_count`、`max_error_seconds`、`unchecked_ids` 和 `positions_verified`。有未核对事件或超差就不要交付。MCP 的 `project_analyze_tempo`、`project_set_tempo_map` 同样处理磁盘工程。旧版只走上面的脚本兼容路径，不能把 1.5.6 的新字段发给旧 CLI。
