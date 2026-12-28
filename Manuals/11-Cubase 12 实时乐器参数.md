# Cubase 12 · 读取与核对当前乐器

**当用户希望查看或修改 Cubase 12 正在使用的乐器时，先用这份指南确认选中了哪一轨、返回了哪些映射槽位，以及哪些值可以核对。** 完整版和 Lite 版共用这条路径。只处理已保存的 CPR 时，走 [已有工程离线操作](04-已有工程离线操作.md) 或 [离线音源与效果器](03-Cubase%20离线音源与效果器.md)，不需要虚拟 MIDI。

## 1　先读取，不改工程

用户已要求查看现场，且 Cubase 已打开目标工程时，请他选中目标乐器轨，确认实际加载了音色。解压完整 ZIP，进入解压目录，运行下方第一条命令。Windows 通常用 `python`，macOS 用 `python3`。需要 Python 3.10 或更新版本。

```text
python cubase12_read.py
python cubase12_read.py --offset 8
python cubase12_read.py --all
```

第一条只查连接和前 8 个槽位。第二条查第 8 至 15 号槽位。第三条按需读完最多 32 页，期间不要切轨、切工程或切音色。选区或映射变化会丢弃本次结果。程序不写值、不切轨、不启动 DAW、不创建端口。找不到匹配版本时，加 `--cli "本机 QQ Daddy CLI 的完整路径"`。只拿到 ZIP 仍需在本机安装相应版别的 QQ Daddy 或取得配套 CLI。

不使用 Python 时，用本机的 `QQ Daddy CLI.exe --project-api -`，Mac 用 `"QQ Daddy CLI" --project-api -`。程序路径含空格时按所在终端的规则引用。每次标准输入只发一个 UTF-8 JSON 对象，发完关闭输入。先发第一行，连接正常后才发第二行。

```json
{"op":"instrument.live.status","host":"Cubase"}
{"op":"instrument.live.parameters","host":"Cubase","offset":0}
```

- `profile=cubase_mapped` 表示当前选中乐器的映射通道。依次确认 `host_ack=true`、`mapping_active=true`、`track` 和 `plugin` 符合预期。旧接口可能不报告版本，`version_verified=false` 时不能断言具体版本。文件名无法确认时请用户核对活动工程。
- 此模式的 `mcp_available=false` 表示没有完整 MCP 调音台能力。MCP 的 `host_status` 可提示下一步。不要继续调用 `list_channels`、`instrument_parameters` 或尝试装载音色。选轨、插件直读、插入效果器、实时写 MIDI 和 CC 均超出本通道范围。
- 要完整枚举，按 `next_offset` 继续，直到它为 `null`。即使某页为空也要按返回的偏移量继续。每页核对相同的 `track`、`plugin` 和 `target`。容量 256 指可映射的位置数，不代表音源提供了 256 个参数。

## 2　仅当连接失败时检查配置

1. 先查 `{"op":"instrument.live.ports"}`。已有合适端口就复用。Windows 可用 loopMIDI 两条独立总线，macOS 可用“音频 MIDI 设置”中的 IAC。仅在缺少合适端口时向用户说明需要配置，不代装驱动。loopMIDI 已运行不代表有端口或宿主回执。
2. 默认从 QQ Daddy 发往 Cubase 的总线为 `QQ Daddy CB To DAW`，返回为 `QQ Daddy CB From DAW`。使用自定义总线时，以实际枚举出来的完整名称为准。同一对端口只供一个正在运行的宿主版本应答。
3. 用户允许更新连接时，使用本版问号说明中的“实时 MIDI 连接”或 `{"op":"instrument.live.configure","host":"Cubase"}`。它沿用已存配置。要指定两条已有总线，另传 `"layout":"buses"`、`"a":"发送端口全名"`、`"b":"返回端口全名"`。检查返回的 `script` 路径。用户“文档”可能重定向，别写死盘符。内容改变时 `previous_script` 指向留存的旧脚本。旧版 QQ Daddy 的配置命令可能将兼容脚本换回旧版。
4. 新端口在 Cubase 启动后才建立时，请用户保存并重启宿主。仅更新脚本时，在 MIDI Remote 管理器重新加载并确认启用了 Qing Audio 的 QQ Daddy Cubase。再查 `tx_visible`、`rx_visible`、`host_ack`。若多个宿主应答，停止写入，分开端口后再查。

## 3　判断槽位是否对应用户要的旋钮

| 看到的现象 | 处理方法 |
|---|---|
| 同一乐器的不同实例仍显示相同名称 | 映射标签可能来自通用参数表。先核对轨道、音色与参数的对应证据。不要按名字猜。 |
| 名字是 `#003`、`#014` | 数字标签也可能有效。不能按井号过滤。 |
| `display_unconfirmed=true`、空显示或 `n/a` | 保留为未确认，程序拒绝写入。如果全部如此，检查是否为空实例或未完成加载。不能将它们当成 0 个真实参数。 |
| `display` 仍显示上次的 dB 数值 | 文本可能滞后。核对归一化 `value`，不同声学单位不能直接填入。 |
| 只有映射名和一个数值 | 无法据此认定具体旋钮。征得同意后，可由用户在独立测试工程中小幅手动改变指定旋钮，再比较同一实例的前后读数并还原。需要按名称精确修改时优先用已保存副本的 `instrument.parameters` 与 `instrument.set`。 |

**映射 `index`、MCP 的 `tag`、离线 VST3 的 ParamID 分属不同接口。** 不按编号或数值碰巧相同建立对应关系。用户提供的 Kontakt 8 案例里，21 个映射名与离线名称均不一致，空实例也显示了标签。这个现象不能推广到所有音源。

## 4　只在确认目标和获准写入后执行

1. 核实唯一工程、轨道、当前预置、实际旋钮与槽位的对应关系。先在停止播放、无录音的测试副本上核对。自动化写入开启或读不到状态时只读，不要替用户操作自动化开关。没有对应证据就停在读取。
2. 重新读目标所在页。以下是构造请求的伪代码。p 是本次 `instrument.live.parameters` 的原始回复，r 是该页已核对的行。禁止照抄上一次会话的数据。

```python
request = dict(op="instrument.live.set", host=p["host"], target=p["target"],
               index=r["index"], name=r["name"], before=r["value"],
               value=authorized_normalized_value)
```

3. `before` 保留完整精度，`value` 为用户确认的 0 到 1 目标值。一次只发一条。写入后等映射稳定再读同一页，通常可先等 0.5 至 1 秒。收到标题变化时 `target` 可能更新。继续编辑前必须重新核对选区、实例、槽位和原值。不要反复用旧令牌提交。
4. `verified=true` 和 `verification_scope=mapped_value_only` 只确认槽位数值。比较新 `value` 与目标，绝对差小于 0.00001 可视为数值一致。`parameter_identity_verified=false`、`disk_verified=false` 表示接口没有验证实际旋钮身份和磁盘工程。超时、回复丢失或 `Target changed before readback` 时先读，不自动重发。如选区不一致就停止。
5. 实时修改先停留在宿主内存。需要落盘时，由用户决定保存或另存。确认文件发生相应变化后再用离线 CLI 核对该实例及已独立识别的参数，必要时在副本重开验证。测试结束需要还原时，使用新查询的目标和当前值，写回记录的原值。测试改动已保存过的，还要确认还原结果也保存了。

## 5　向音乐人报告

分开报告当前轨道与音源、已核对的槽位及归一化值、实际控制项是否确认、CPR 是否保存并重读。没有读到信息就写“未确认”。不改动用户工程来证明可以写入。

Windows 用户在 Cubase 12.0.70、旧版 CLI 和手工适配脚本上反馈过读写、切轨拒绝和保存后回读。用户已用 Windows Cubase 12.0.70 和 1.5.12 内置脚本完成握手，未选中带音色的乐器轨。具体参数读写和 Mac 实机仍待验证。这次实机反馈中 host_ack 和 mapping_active 为 true，但参数列表为空。先检查所选乐器，不能据此判定旋钮可写。依据 [Steinberg 版本说明](https://steinbergmedia.github.io/midiremote_api_doc/versions/) 和 [回调说明](https://steinbergmedia.github.io/midiremote_api_doc/new_in_v1.1/)，兼容路径使用参数事件回执，不依赖空闲回调。

