# QQ Daddy 1.5.17 · Cubase 跨机复测

这份材料让音乐人和 Agent 不用提供自己的作品，就能区分标准 MIDI、DAWproject 导入和保存后读取在哪一步出现差异。它只用于测试，不要并入正在制作的工程。全为同音高的密集测试事件，无需播放。用空白工程，不要接通外部 MIDI 设备。

## 给音乐人

1. 解压整个 ZIP。每次只测一个 Cubase 版本。记下版本号和电脑系统。
2. 在独立空工程导入 A.mid，保留原始速度 120、通道和起始位置，不量化，不做移调。使用 Cubase 另存 A1.cpr，并按原范围导出标准 MIDI 类型 1，命名为 A1.mid。
3. 在另一个独立工程打开或导入 B.dawproject，使用同样的设置，另存 B1.cpr 和导出 B1.mid。若宿主不支持此格式或报错，只记录实际表现。不要为了获得结果手工补控制点。
4. 让你电脑上的 Agent 运行下面的检查。反馈时只发报告 JSON、宿主版本、导入选项和现象。请自行查看报告后再分享。无需发送个人工程、插件、录屏或路径。

## 给 Agent

本包只用 Python 3.10+ 标准库。先完整解压，在解压目录运行。macOS 通常把 python 改为 python3。只收到本包不代表同意接管正在运行的宿主。没有导出的文件时只能完成第一行，并告知还缺哪一份。

```text
python compare_smf.py A.mid --report baseline.json
python compare_smf.py A1.mid --report midi-roundtrip.json
python compare_smf.py B1.mid --report exchange-roundtrip.json
```

第一行验证脚本和原始对照文件。后两行分别比较两条路线。参考文件是 Type 1、960 PPQ。脚本把不同 PPQ 的位置化为等值拍数。支持 Type 0 或 1 的普通 PPQ 格式，不处理 SMPTE 时基。报告名必须尚不存在。

- 参考为 21 条含事件的 MIDI 轨，2,856 个音符和 6,872 个 7 位 CC。CC1 有 4,592 个，CC11 有 1,240 个，CC58 有 765 个，CC64 有 275 个。两份输入来自同样的测试数据。B 中 CC 存放在轨道层的 channelController 数据里。
- `on`、`off` 和 `cc` 分别列出参考数、实测数、缺失和多出。`event_sets_match` 比较起止拍、音高、力度、通道以及 CC 编号和值，不比较释放力度。相同数量也可能有差异。`track_groups_match_ignoring_order` 额外检查事件的轨道归属，忽略轨道顺序和空轨。都不能证明声音、控制器映射或自动化完全等同。
- `unavailable` 代表没有有效读数。若 A1 已变化，先核对两边的导入导出设置、通道及范围。若仅 B1 变化，问题范围缩小至该交换路线，仍需区分交换文件的表示方式、宿主导入及导出行为。单凭这个结果不能给某一方定责。

## 有 QQ Daddy 时多看一步

以下命令只读取文件，适合 1.5.15 和 1.5.17。多版本共存时追加 `--cli "QQ Daddy CLI 的绝对路径"`。1.5.15 等较旧版本返回 `summary_only`，只能核对汇总。1.5.17 还能直接读 B.dawproject 的分类计数。遇到 `partial` 或 `incomplete` 时保留警告，再分项核对。

```text
python project_check.py --source A.mid --compare-to A1.cpr --report saved-A.json
python project_check.py --source A.mid --compare-to B1.cpr --report saved-B.json
```

如果 B1.mid 有 CC 而 B1.cpr 读不到，请记录保存和解析环节。如果两份都读不到，检查 Cubase 内 CC 是出现在片段内部还是自动化轨道上。两项检查都没有联网和自动回传功能，不会覆盖已有报告。

