# 读取自行保存的 MIDI

`read_midi.py` 从指定的标准 MIDI 文件读取音符事件、速度图和拍号，向标准输出写 JSON。它使用 Python 3 标准库。若文件来自 Prism 的 Save MIDI，可以按文件哈希在工程中记录导出来源。普通 MIDI 文件也采用这一格式，所以读取器始终返回 `producer_verified=false`。Prism 官方将可编辑的 MIDI 和 PITCH 显示层分别定义。这个入口取得的数据范围是 MIDI 事件。[Prism 使用说明](https://docs.aurallysound.com/prism/using) · [标准 MIDI 文件规范](https://midi.org/standard-midi-files)

## 调用

在 PowerShell 中用合成样本检查读数，或将最后一个路径换成实际导出的文件。

```powershell
$reader = 'D:\Projects\Prism-Pitch-Access\midi\read_midi.py'
$mid = 'D:\Codex\Temp\Prism-Pitch-Access-20261129\midi\synthetic-tempo-ppq.mid'
python -B $reader $mid
```

如已确认文件 tick 0 对应工程 12.5 秒、剪辑起点在工程 12.75 秒，可以给出两个偏移。

```powershell
python -B $reader $mid --project-at-file-zero 12.5 --clip-start-project 12.75
```

文件 tick 0 的工程位置需由调用方提供。还可以用一对已知位置求它的值，例如同一音头位于文件 0.4 秒和工程 10.9 秒，则工程中的文件零点为 10.5 秒。此换算适用于两边以相同速度播放的情况。宿主改变速度或拉伸选区时，需要另外提供相应映射。剪辑时间可以为负，表示事件早于剪辑起点。

## 返回字段

| 字段 | 含义 |
| --- | --- |
| `schema`、`source_file`、`sha256` | 格式标识 `smf.notes.v1`、输入绝对路径和整个输入文件的 SHA-256 |
| `format`、`track_count`、`ppq` | 文件类型 0 或 1、轨道数及每四分音符 tick 数 |
| `tempo_events` | 文件中保存的 Set Tempo 事件，给出 tick、轨道编号、文件秒和每四分音符微秒。首条事件之前按 SMF 默认值 500000 计算 |
| `meter_events` | 文件中保存的拍号，包括位置、分子、分母、每个节拍器脉冲的 MIDI 时钟数及每个 MIDI 四分音符的记谱三十二分音符数 |
| `notes` | `track_index` 从 0 起算，`channel` 为 1–16，`port` 在文件未指定时为空。每个音符含 MIDI 键号、按键力度、松键编码、起止 tick 及文件起止秒 |
| `off_encoding`、`off_velocity` | 普通 Note Off 保留松键力度。Note On 的力度为 0 时记为 `note_on_zero`，此种编码没有单独保存松键力度 |
| `project_sec_at_file_zero`、`clip_start_project_sec` | 调用方给出的工程锚点，未知时为空。给定第一个值后音符增加 `start_project_sec` 和 `end_project_sec`。再给出第二个值则增加 `start_clip_sec` 和 `end_clip_sec` |
| `pairing_counts` | 同轨、同端口、同通道、同键的重叠起音数、无配对松键数、无松键的起音数。重叠时按先入先出配对，缺失松键的音符保留空结束位置 |

每一段速度都参与 tick 到秒的换算。音符长度按文件的按下和松开事件计算。延音踏板或采样器尾音的实际响音长度，以及弯音和控制器曲线均超出此接口的输出范围。各轨有独立的音符配对队列。相同 tick 在不同轨道指定相互冲突的速度时返回错误。类型 2 独立序列、SMPTE 时间基、RMID 包装和截断数据也会返回错误。文件的可选 SMPTE Offset 元事件不用于设置工程播放锚点。

## 读回对照

合成 reader 测试文件 `synthetic-tempo-ppq.mid` 的 SHA-256 为 `9a86d463e3c74d7d722578fd7dc63c6a319f27495aa6e398787bf096bb9becfd`。这是直接生成的 SMF，用于验证读取器。文件有 3 轨、480 PPQ，速度在 tick 480 从每四分音符 0.5 秒变为 1 秒，拍号在 tick 960 从 4/4 变为 3/8。

| 轨道编号 | 键号 | 起止 tick | 文件起止秒 |
| --- | --- | --- | --- |
| 1 | 60 | 0–240 | 0.000–0.250 |
| 2 | 60 | 120–720 | 0.125–1.000 |
| 1 | 64 | 480–960 | 0.500–1.500 |

第二个合成文件验证默认速度、同键重叠、未配对松键和缺失结束。另一组输入验证 SMPTE、类型 2、冲突速度、截断和无效 running status 都返回错误。Prism 的转录准确度及 PITCH 层需用独立的插件读回证据评估。
