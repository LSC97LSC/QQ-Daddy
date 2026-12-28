# Prism 的全局偏好与实例状态

`read_settings.py` 向标准输出写 JSON。默认读当前 Windows 用户的 `%APPDATA%\AurallySound\Prism\Prism.settings.xml`。给出 `--file` 可以读事先保存的同格式副本。给出 `--component-state` 则读取宿主通过 VST3 `IComponent::getState` 单独保存的原始文件。

```powershell
$reader = 'D:\Projects\Prism-Pitch-Access\settings\read_settings.py'
python -B $reader
python -B $reader --component-state 'D:\Codex\Temp\Prism-Pitch-Access-20261129\host\weak-final\component.state'
```

## 全局偏好

`prism.user-preferences.v1` 的 `values` 包含实际存在的已知键，值按 XML 中原始字符串输出。此文件描述用户保存的选择。具体片段采用的算法需以相应实例或分析归档为准。

| XML 键 | 本机实读值 | 含义 |
| --- | --- | --- |
| `AlgoName` | `general` | 全局保存的算法名称 |
| `FollowDawSelection` | `1` | 跟随 DAW 选择的开关 |
| `SnapSettings` | `5\|1/16\|0.25\|0` | 编辑器吸附设置，包含网格文字 1/16。其余分段保留原编码 |

本机该文件为 211 字节，SHA-256 为 `53c778eb1911f8b48d0f61e565755868f63dacfc9b5c46b58b4c675af888ceeb`。本次独立宿主测试前后均得到这一散列。

## VST3 实例的编辑器状态

`prism.component-ui.v1` 从 `VC2!` 之后读取 32 位小端长度，只解释该长度界定的 `pluginState/ui` XML。输出给出 XML 长度、后续字节数、文件路径与属性原文。实际输入的插件身份来自保存此流的宿主记录。

| XML 属性 | 6 秒泛音片段 `weak-final` | 3 秒静音片段 `silence01` | 解释 |
| --- | --- | --- | --- |
| `editingTrack` | `Test track` | `Test track` | 编辑轨道名，名称可能重复 |
| `isLoop` | `0` | `0` | 循环开关编码 |
| `loopRange` | `0\|6` | `0\|3` | 保存的循环范围，零起点与移位对照中均对应所选范围在工程中的起止秒 |
| `visTime` | `0\|10` | `0\|10` | 视窗的水平范围原值。移位对照显示该范围随工程位置变化，数值与工程秒一致 |
| `visNote` | `297\|504` | `711\|792` | 编辑器纵向范围的原值。音高坐标单位未标定，不宜换算成 MIDI 键号 |

两个带编辑器状态的快照均含 157 字节 XML 和 61 字节尾部。相同泛音片段的无编辑器对照返回 `<ui/>`，解析结果为 `values={}`。从这些属性只能读到视窗和循环设置。用于 PITCH 内容和音符定位的数据另由 Prism 的 ARA 文档归档及宿主片段描述提供。

移动同一份 6 秒音源的测试给出了独立的时间坐标对照。完整音源从工程第 12 秒播放时，`loopRange` 为 `12|18`，`visTime` 为 `9|19`。改用源第 2.25 秒起的 2.6 秒，并仍从工程第 12 秒播放时，`loopRange` 变为 `12|14.6`，`visTime` 为 `5.6|15.6`。两次的 `visNote` 均为 `297|504`。素材帧定位应使用源时间和宿主提供的片段映射。
