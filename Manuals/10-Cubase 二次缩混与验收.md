# 用 Cubase 当前混音导出一个成品

如果只想让几段音频在工程里变成新波形，请转到 [12-Cubase 就地渲染.md](12-Cubase%20就地渲染.md)。先决定 Insert 和主效果要不要写入 WAV。以下总线导出命令不负责就地渲染。

当用户要求“按现在的混音再缩一次”“从 Stereo Out 导出”时，按本篇走。**发声和导出交给 Cubase 自己。** QQ Daddy 负责核对工程和定位器、守住单次导出、跟踪新文件并检查音频。把整首歌的主唱平衡、自动化、发送、侧链、编组、总线效果或延迟补偿算进去，需要宿主加载完整现场。

## 先分清要交什么

| 需求 | 入口 | 证明范围 |
|---|---|---|
| 改保存过的工程、交一份 CPR | 第 04 篇，离线 CLI | 能验证写回的字段。保存状态不含未保存的现场调节 |
| 听一条轨上的几秒效果 | `render_segment` 的 saved 链 | 默认推子前。[第 04 篇](04-已有工程离线操作.md) 还可比较静态推子后、单声道布局和至多 8 轨的合计。验收总线仍需原生导出 |
| 核查刚刚的信号或插件曲线 | `listen_audio`、`measure_audio`、第 09 篇 | 仅该监听点或插件的可用记录 |
| 交整首或一个范围的成品 | 本篇。先做预检，再由 Cubase 前台导出，最后验收 | 文件结构与音频指标可离线检查。总线与听感需单独确认 |

**支持范围**　两版均可离线预检 CPR 和验收导出文件。Windows Cubase Pro 14.0.41 已在独立测试工程通过 MIDI Remote 完成原生单次导出。适用于已保存工程、唯一 Stereo Out、定位点、48 kHz、24 位交织立体声 WAV。需要可见窗口、已核实的设置和收起的空队列。中文窗口的缩放或布局不同可能无法匹配。Mac 端原生单次导出待实测。现场有未保存的修改时，由用户在当前工程单次导出。

## 先问清成品要经过哪条总线

拿到“导出一版”时，先确认用刚保存的 CPR 还是正在听的现场，然后确认总线全名、左右定位、编码和新文件名。有未保存改动、硬件回送或需要实时导出时，走路径一或路径二。不要自动保存用户的工程。要取已保存的完整立体声总线，可以先做下面的离线检查。

1. 打开同版 CLI，运行本篇的 `demo`。预检用 `state="saved"`。读取 `plan.left_seconds`、`plan.right_seconds` 和 `plan.seconds`。用户要求的范围不一致时停下，不能用画面帧数倒算。没有授权就不要调整定位器。
2. 看 `saved_bus.status` 是否为 `matched`、`stereo` 是否为 true。找不到时从 `available` 对照完整名称，重名要先消除歧义。按 `slots` 顺序核对 `name`、`active`、`post_fader` 和 `external_sidechain`。槽位从 0 开始。总线插入整组旁通、链条不明确时，不能断言最后一级生效。
3. 要求经过最后一只 Limiter 时，先让制作人确认型号或核对保存的名称。第二次预检传 `required_last_insert`，例如 `"Pro-L 2"`。随包脚本的 `plan` 同样可加 `--required-last-insert "Pro-L 2"`。名称不一致、已停用且不再是最后一级、整组旁通都会阻止这项确认。不要删掉要求反复尝试。插件内部旁通、授权、现场路由和声音仍需另外核实。
4. `ready=true` 只说明可以核对计划。检查 `native_blockers` 和 `plan.existing_name_changed`，核对新路径。只有文件预检时，不用安装虚拟 MIDI 或打开 Cubase。

**当前验证范围**　Windows 版 Cubase 14.0.41 的合成测试工程在 Stereo Out 保存了 Pro-Q 4 和 Pro-L 2。早期实验映射和随后 1.5.14、1.5.15 安装版的标准 CB 映射都完成过单次导出。1.5.15 用原端口重启握手，临时收起已知为空的队列。导出的 5.5 秒立体声 WAV 与手动对照逐样本相同，均为 48 kHz、24 位、264,000 帧。退出独立宿主后队列自动恢复展开。展开时直接提交会被拦截。此结果只覆盖已核对的前台窗口和测试工程。多输出、已有排队任务、复杂发送与侧链、未保存混音、插件内部旁通和 Mac 实机仍需分别验证。


## 路径一　新手从这里开始，不用配置 MCP

把 ZIP 完整解压。在解压目录打开 PowerShell，以下用 `$qq` 表示先按主指南找到并核实的同版 CLI 绝对路径。Mac 用 python3 和真实 CLI 路径。脚本只需要 Python 3.10+ 标准库。

1. **先做练习**。下面的命令只读包内 Melody.cpr，用模拟的现场区间和一秒合成 WAV 试通检查。预期结果为 `file_verified=true`、48000 帧、双声道、`host_export_tested=false`。没有打开 Cubase。

```powershell
python cubase_mixdown.py --cli "$qq" demo
```

2. **确认底稿**。读最新正式 CPR 的路径、修改时间、SHA-256、`summary` 和必要的 `query`。确认用户需要的是刚保存的版本还是当前尚未保存的平衡。旧候选可能没带上最新调整。需要修改时先另建副本，经用户授权才切换项目。别为导出擅自保存、覆盖、关闭正式工程或卸载插件。激活候选后等待加载完成，逐项检查缺失媒体、禁用的替代轨、ARA、事件包络、静音与独奏、自动化读取、发送、侧链、编组、推子前后插入、输出和延迟补偿。只截去某段尾部时保留前面的独奏。定制的事件分割和淡化脚本不属于本工具。gap_count 不能独立证明素材全在。

3. **生成预检单**。改成实际路径，先选已存在且可写的导出目录。工程里的 Mixdown 是常用选择。下例采用已保存定位器，导出 48 kHz 立体声 24 位 WAV。要实时导出时加 `--realtime`，涉及外部硬件须先确认回路和实时要求。

```powershell
python cubase_mixdown.py --cli "$qq" plan "D:\Session\Mix.cpr" "D:\Session\Mixdown\Review.wav" "review.json" --bus "Stereo Out" --rate 48000 --encoding PCM_24
```

预检单只以新文件写入。检查 `plan.source`、`source_sha256`、`mtime_ns`、`cycle`、`left_seconds`、`right_seconds`、`seconds`、`output`。重名时按返回的新名称导出。已保存定位器只接受唯一、有效、秒域的 Cycle Left/Right。PunchToCycleLink 单独显示。空范围、反向、重复字段或未知时间域需要先在宿主核查。不会改定位器、打孔点或速度图。

如果用户明确要现场版本，先核对当前工程及精确起止时间，再用下例的 `--live-seconds`。两个数为左右定位器的秒值，不是“起点和时长”。下例相差 112 秒，数字只用来演示。24 fps 面板帧数不能还原样本位置。现场数值来自操作者，`ready=true` 仅表示预检单可用，宿主状态仍需确认。

```powershell
python cubase_mixdown.py --cli "$qq" plan "D:\Session\Mix.cpr" "D:\Session\Mixdown\Review.mp3" "review-mp3.json" --bus "Stereo Out" --rate 48000 --encoding MP3_320 --live-seconds 2.678254951 114.678254951
```

4. **由 Cubase 原生导出一次**。没有操作前台的许可时，把这一小段交给用户。能用前台的 Agent 也要在每次焦点变化后重新确认窗口归属。导出窗口和文件对话框可能附属于工程窗口。

   - 确认活动工程的完整路径、保存状态和左右定位器。记录原活动工程及临时设置。文件 → 导出 → 音频缩混。
   - 选“单个”，在 Output Channels 选用户指定的总线，例如 Stereo Out。范围选定位器。切勿选到单独主唱、编组、循环标记或多通道。
   - 确认输出目录和文件名符合 `plan.output`。选 Interleaved。按预检单设置编码、采样率和实时开关。MP3_320 指 44.1 或 48 kHz、320 kbps 恒定码率。导出后什么也不做。
   - **看到“开始导出队列”就停。** 收起队列三角，确认底部变为“导出音频”。不选、不清空、不执行旧任务。核对无误后只点一次。若出现冲突选“创建唯一文件名称”，不要替换旧文件。遇到真实文件名与预检单不同，停止原跟踪，查实新文件后按下方独立 CLI 验收，严禁按目录最新时间猜文件。
   - 等宿主明确完成。出现 0 字节文件、进度条消失或停止增长都不足以证明完成。若中断，保留残留文件，改用新路径重做。确认完成后按需恢复临时设置和原活动工程，旧队列保持原状。

5. **验收**。确认宿主完成才传 `--finished`。MP3 使用对应的 review-mp3.json。对两次同起点同长度的无损导出可加 `--reference "D:\Session\Mixdown\Manual.wav"`，脚本按采样零偏移做差。

```powershell
python cubase_mixdown.py --cli "$qq" check "review.json" --finished
```

检查帧数、采样率、声道、实际编码、峰值、RMS、首中尾峰值、静音、超满幅和 SHA-256。PCM 时长容差 1 帧，支持标准 RIFF 的 PCM_16、PCM_24、FLOAT。MP3 必须逐帧通过 320 kbps 检查，解码时长允许少 1 个样本或多 3456 个样本。112.000 秒的范围在 48 kHz 下可能解码为 112.056 秒，须再检查尾部，不能据此擅自裁掉音乐。无损对照 `comparison.identical` 仅说明在零偏移下样本是否相同。随机调制、外部硬件和自由运行振荡器可能带来差异。

**最后一定区别文件通过和混音通过。** 试听开头、主副歌、最后一个字、效果尾巴和下一段入口。无听音条件时写“未试听”。`file_verified=true` 只说明结构、解码和请求的技术规格通过。缺失路由、导错工程、尾音被截、静音或过载仍有可能。报告中分开写底稿、现场确认者、输出总线、定位器、文件、数值、听到的内容及尚未验证项。

## 路径二　已有本机 MCP 时，跟踪一次导出

在同一个 `--daw-mcp` 或 `--cubase-mcp` stdio 会话里依次调用。无需建 MIDI 端口。这里的 job 属于 QQ Daddy，无法用来标识 Cubase 自己的队列。所有布尔核对项都要有实际证据，未知就停。

1. `cubase_mixdown_preflight`。先用 project_summary 或 CLI summary 获取真实摘要。将示例中的占位项换掉。现场模式用 `state: "live"` 并增加 left_seconds、right_seconds。默认不读窗口。

```json
{"source":"D:/Session/Mix.cpr","source_sha256":"<64位摘要>","output":"D:/Session/Mixdown/Review.wav","bus":"Stereo Out","state":"saved","sample_rate":48000,"encoding":"PCM_24","realtime":false}
```

2. `cubase_mixdown_submit`。核实上面第 4 步，回传 job、plan_sha256 和逐项核对结果。下例 `operator` 仅启动跟踪，返回 invocation=none 后由人点“导出音频”。不要自动填写核对项。预检单有效 10 分钟，源文件变化、输出被抢占、重复提交都会被拒绝。

```json
{"job":"<原会话返回的job>","plan_sha256":"<预检单摘要>","method":"operator","checks":{"project_and_state":true,"single_output":true,"locator_seconds":true,"format_and_path":true,"queue_collapsed":true,"export_audio_only":true,"no_after_action":true,"unique_name":true,"realtime_mode":true}}
```

可选前台试验限 Windows 或 Mac 的 Cubase 14。Mac 如返回 `accessibility_not_authorized`，可继续手动导出，预检和成品验收不受影响。只有确需按钮试验时，才由机主决定是否在“系统设置 → 隐私与安全性 → 辅助功能”授权。遇到 `cubase14_not_frontmost`、`project_path_changed` 或 `export_controls_unconfirmed` 先核对前台应用、工程路径和导出窗口。请勿盲发快捷键。

先获得明确许可，完成设置并保持音频缩混窗口在最前。另做一次 `inspect_dialog=true` 的预检，仅当 `dialog.available=true` 且人工复核一致，才可在 60 秒内用 `method="invoke_button"`。只尝试调用同一窗口里的“导出音频”按钮一次。控件不可读就走 operator。焦点、窗口或选项发生变化时不继续。requested 只代表已请求，unknown 必须先查看宿主。切勿因超时再点一次。不会自动打开窗口或切换工程。

3. `cubase_mixdown_status` 传 `{"job":"<job>"}`。间隔至少 2 秒按需检查。waiting_for_file、empty、writing、stable 依次表示等待、空占位、变动中和暂时稳定。宿主中断时调用 `cubase_mixdown_cancel` 并传同一 job。它只撤销本会话的待提交或跟踪，不删文件、不发送停止或 Esc。需要中断原生导出时，先在 Cubase 确认当前单次任务归属，再由操作者取消。
4. `cubase_mixdown_verify` 传 `{"job":"<job>","host_finished":true}`，可另加 `reference`。会话退出或过期后用下面的 CLI 验收文件。务必按上面的试听要求收尾。

## 路径三　独占 Cubase 14 的实验接口

仅在用户允许单独打开一个可见的 Cubase 14 测试实例时试用。它依赖宿主原生缩混窗口和可读取的控件。不能假设有无窗口导出能力。先用 `tools/list` 确认有 `cubase_mixdown_native`。没有这项就退回前两条路径。不要去关闭用户正在用的宿主。

**第一次准备**　使用同版主程序、同版 MIDI Remote 脚本和双向专用端口。先确认用户同意独占启动。A 只打开窗口，B 需要采样标尺和完整可读控件。要用 MIDI Remote 执行单次导出，请先读下方 C 的条件再启动。若要交付当前未保存的混音，走路径一。

**先检查**　在同一 MCP 会话按路径二第 1 步预检，把实际返回的两个值替换到下列每次调用里。每行是一次独立的请求参数。看完上一步结果再决定下一步，禁止把示例整段当成批处理。

```json
{"job":"<job>","plan_sha256":"<plan_sha256>","action":"check"}
```

- 只有 `can_attempt_launch=true` 才能进入下一步。这一步只检查文件和运行条件。遇到 `host_in_use` 要保留现场。遇到 `working_folder_moved` 或 `working_folder_unknown`，请先由用户在 Cubase 核实工作目录并保存一份独立工程，重新预检。不要替用户选择“新建”或“旧”。
- 出现 `factory_adapter_conflict` 或需要临时收起时先读下文。只选一种启动方式。

### 先排除映射问题，再看缩混窗口

这一步适用于已获准启动独立 Cubase 14 的 Agent。**离线写 CPR、读取已保存工程和验收现成 WAV 都可直接用 CLI，不需要 MIDI Remote。** 整条总线交给 Cubase 引擎时才按这里检查。已有标准 CB 双向端口就先用标准映射。NU 留给 Nuendo，MX 是选配。

| 当前看到什么 | 下一步 |
|---|---|
| `ready=true` | 只代表保存的 CPR 通过预检。调用 `cubase_mixdown_native` 的 `check`，优先用 `adapter="standard"`。 |
| `factory_adapter_conflict`，或每次重启脚本又变旧、消失 | 停在启动前，按下面的“两份脚本”核对。反复装主程序无法证明控制器已更新。 |
| `Missing or changed dedicated MX mapping` | 当前查的是可选备用映射。未配 MX 时返回标准映射查原因。不要为了消除提示抢占另一宿主的端口。 |
| `can_attempt_launch=true` | 只说明可以尝试。按用户许可启动独立副本，等待工程、混音台和插件加载完成，核对返回的副本名。 |
| 首次 `host_status` 报 `No matching MIDI Remote reply` | 工程窗口可能先于驱动就绪。在仍是本次独立副本时，隔几秒重查只读状态，最多几次。持续无响应则核对两端口方向、驱动版本和激活状态，停止写入。不要重发 `launch` 或任何导出命令。 |
| 握手通过，`review_single` 提示 `queue`、`button`、`range` | 这一步检查的是缩混窗口。先确认队列内没有旧任务，再收起队列，底部应为“导出音频”。有旧任务时停下并保留。禁止运行“开始导出队列”，不要把折叠状态当成空队列证明。 |
| Windows 的 `review_single` 提示 `Check encoding`，但编码看起来正确 | 先核对采样率、位深、声道和实际按钮。鼠标悬停可能让控件变色。请用户把指针移到窗口外，保持缩混窗口在前台且无遮挡。只有确认尚未提交、仍是原任务且开窗未满 120 秒，才重试一次只读的 `review_single`。仍失败就停止。不要跳过检查，提交后或结果不明时只用 `collect` 查原任务，切勿重发。 |

**两份脚本如何核对（Windows Cubase 14）**

1. 先只读。用系统实际文档目录定位 `Steinberg/Cubase/MIDI Remote/Driver Scripts/Local/`，用 Cubase 14 安装目录定位 `midiremote_factory_scripts/Local/`。两处查找的相对文件都是 `Qing Audio/QQ Daddy Cubase/Qing Audio_QQ Daddy Cubase.js`。记录存在性、文件哈希、控制器名称、端口和用户映射。不同电脑的端口配置不同，不能拿别人的文件哈希或端口名直接覆盖。
2. 用本机 QQ Daddy 的 `_internal/instrument_host/QQ_Daddy_Remote.js` 和原 Cubase 端口配置核对。模板有占位符，不能原样装进去。**两份同样旧也会冲突**。需要保留原来的 `Instrument` 映射页和端口方向。新版应含 `Perform Audio Export`。只查字符串仍不足以判定可用，以安装版检查和重启后的握手为准。
3. 这台 Windows 14.0.41 实测会重建对应的 Local 子目录。只迁出旧文件却留下同名空目录时，文档目录中新放的脚本也曾在重启时消失。**仅当确实有这个问题**，由获得明确授权的维护者在宿主完全退出后，先把两份脚本、对应端口配置和用户映射备份到扫描路径外。只更新已确认属于 QQ Daddy 的原有副本，使其与本机生成的标准脚本一致。没有同名冲突时不要主动往系统目录新增驱动。遇到自定义脚本、权限或来源不明，停下请用户决定。不要修改其他控制器、厂商脚本或文件夹权限。
4. 重新运行安装版 `check`。首次验收使用独立测试工程，重启后复查脚本并调用 `host_status` 和 `list_channels`，两者参数都是 `{"host":"Cubase"}`。确认 `app=Cubase`、版本 14、`active=true`、`mixdown_dialog_v1=true`、`mixdown_single_v1=true`，会话一致且能读到预期测试轨，再继续下文 C。不要用临时测试映射成功来推断日常安装已经成功。



### 让临时收起的队列恢复原状

“队列”指 Cubase 音频缩混窗口的批量导出列表。展开时按钮可能是“开始导出队列”，会涉及其他任务。**只有确认没有任务，才可以为这一次单次导出临时收起。** 隐藏列表不会清空任务。工程已打开时不要改全局设置。

1. **先确认空队列**。用制作人事先确认过的空队列工程，或先由制作人在 Cubase 中核实。若有任务、不能确认、工程内容变了或不允许临时调整显示，走路径一。不要删除旧任务，也不要凭同名工程的历史记录判断。
2. **先查后开**。在同一 MCP 会话中，用预检返回的真实任务和指纹。获准独占启动并临时收起后，用下列第一条请求检查。若 `queue_view.expanded=false`，已收起，不写偏好。若为 `true`，启动时临时收起。只有知道队列确实为空时才发送第二条。下列示例中的工作目录须替换为本次预检读回的绝对路径。不要把这两条和上面的普通启动示例重复执行。

```json
{"action":"check","job":"<job>","plan_sha256":"<plan_sha256>","adapter":"standard","mixdown_directory":"<saved_bus.mixdown_directory>","temporary_queue_view":true}
```

仅在 `can_attempt_launch=true` 且上述条件都满足时调用一次。

```json
{"action":"launch","job":"<job>","plan_sha256":"<plan_sha256>","adapter":"standard","mixdown_directory":"<saved_bus.mixdown_directory>","allow_isolated_launch":true,"temporary_queue_view":true,"empty_queue_confirmed":true}
```

3. **等启动**。使用语音输入时，先松开右 Alt，启动画面期间尽量先别按。QQ Daddy 在启动前等待 Windows 左右 Alt 或 Mac Option 等修饰键连续松开 1 秒，最多等 15 秒。遇到版本选择框请让用户按自己的授权选择，不代替用户选 Pro。等待超时未启动则先检查恢复状态，再用新预检。完成握手再按 C 操作。临时收起不会代替 `review_single` 或提交前的逐项核验。
4. **收尾**。仅有 `queue_view.state=restore_after_exit` 时需要恢复。记录返回的 `queue_view.token`。成功、取消、未提交和报错都一样，先核对是否仍在导出，再让这次独立的 Cubase 正常退出。宿主退出时会保存偏好，所以要等进程结束后才恢复原显示。不要强退宿主，不要替用户处理未保存的工程。若出现是否保存临时副本，先核对随机副本名。取消跟踪不会关宿主，提交结果不明时绝不重发。
5. **复核和恢复**。用同一账号的同版 CLI 执行 `"<CLI>" --mixdown-queue-status`。正常退出后应为 `state=none`，`expanded` 与起初的值一致。若仍为 `pending`，等几秒只读复查。仅在 Cubase 和 Nuendo 已完全退出、确认是本次的令牌且存在恢复授权时执行 `"<CLI>" --mixdown-restore-queue <token>`，再查一次。PowerShell 在带引号的程序路径前加 `&`。配置异常、令牌不匹配、其他实例正在运行时停下，保留现场。不要用旧的整份偏好文件覆盖新设置。

这两个开关只用于单次导出路径。不要传给 `open_dialog`、`export`、`review_single`、`submit_single` 或 `collect`。没有这些字段的旧版本请按原有人工方式核实和收起队列。Windows 14.0.41 已测的偏好布局与其他系统可能不同，Mac 需要实际工程和可用的辅助功能回读，未知布局自动停止。



### 普通启动（已使用临时收起启动的请跳过）

**只启动一次**　得到明确许可后调用下面这一步。保留原 CPR 和媒体，生成同目录的独立副本。先记下返回的 `isolated_project` 和 `staging_file`。只在该副本加载完成、没有缺失媒体或插件提示、播放及录音已停止时继续。即使启动成功也还没有导出。

```json
{"job":"<job>","plan_sha256":"<plan_sha256>","action":"launch","allow_isolated_launch":true}
```

**A、B、C 三个分支只能选一条。** 副本必须处于前台。不要通过脚本切换用户窗口。

**A　只打开窗口，交给人确认**　只希望带到导出界面、标尺显示时码，或不确定能否读取全部控件时，用这条。它只请求打开音频缩混窗口，不会调用导出按钮。

```json
{"job":"<job>","plan_sha256":"<plan_sha256>","action":"open_dialog"}
```

返回 `dialog_only` 后核实窗口是否出现。把 `transport_display` 原样告诉用户，按上面的人工流程确认精确定位器、单个输出、格式和新文件名。由人确认并完成导出后，按实际产物路径用 `mixdown.verify` 核验。此任务不再允许 `export`、`review` 或 `collect`。关闭窗口、没有看到窗口或超时，都不要再发送一次。

**B　通过辅助功能尝试调用单次按钮，仅用于验证**　必须已经确认保存定位器与实际采样点一致。仅调用一次 `export`。它请求打开窗口，确认输出名预览、总线、队列、格式和定位器后才可能触发单次按钮。不要直接发送“开始导出队列”或通用导出命令。

```json
{"job":"<job>","plan_sha256":"<plan_sha256>","action":"export"}
```

- 仅当返回 `state="opening"` 且确认没有提交过按钮时，可在 120 秒内用相同参数将 `action` 改为 `review`。它会重读窗口，条件满足时可能触发一次导出。不要用它轮询。
- 无回执、报错、`dialog_unknown` 或 `invocation_unknown` 都要停下。先核实窗口、进度与新文件。不要再提交，不要换一个任务重试。仅想查看进度时用 `cubase_mixdown_status`。本地取消跟踪不会停止 Cubase。
- 只有 `submitted` 才进入收取步骤。每次最多等待 45 秒。等待中只重复 `collect`。有同工程、同定位器、同总线的无损人工对照 WAV 时可同时传绝对路径 `reference`。不要将输出本身当作对照。

```json
{"job":"<job>","plan_sha256":"<plan_sha256>","action":"collect","wait_seconds":30}
```

### C　只发一次原生单次命令

适用于**已保存的 CPR、唯一的 Stereo Out、定位器、48 kHz、24 位、交织立体声 WAV**。本轮 Windows Cubase Pro 14.0.41 实测。需要独占可见宿主、同版 MIDI Remote 和已核实的预设。Mac 需要辅助功能返回完整的控件，尚待宿主实测。其他版本、多个输出、已有队列、现场未保存改动、硬件实时回送、MP3 或不明状态，走路径一。不要改用户工程来满足这些条件。

1. **先检查版本和底稿。** 运行 `tools/list`。确认 `cubase_mixdown_native` 的 `action` 中有 `prepare_single`、`review_single`、`submit_single`。只有 `open_dialog` 时只可打开窗口。先用路径二的预检拿到真实的 `job` 和 `plan_sha256`。从预检的 `saved_bus.mixdown_directory` 读取宿主工作目录。副本可能保留旧工作目录，光看 CPR 文件位置会找错文件。若与文件旁的 Mixdown 不同，请核对实际位置，获准后把该绝对路径原样作为 `mixdown_directory` 同时传给 `check` 和 `launch`。读不到时改用人工导出。
2. **确认启动条件。** 按上文分别执行 `check` 和一次 `launch`。有缺失插件、媒体、旧队列或其他提示先停下。用户正在使用 Cubase 或 Nuendo 时不要关闭或接管。启动成功后仅对新副本发送下一步。以下每行只在上一步通过后单独调用。

```json
{"job":"<job>","plan_sha256":"<plan_sha256>","action":"prepare_single"}
```

3. **核实实际窗口。** 状态须为 `single_open`。对照 `isolated_project`、`staging_file` 和准确的定位范围。确认只勾选单个 Stereo Out，范围为定位点，文件预览为随机副本名加 .wav，使用工程 Mixdown 文件夹，冲突时询问。选择 Wave、48 kHz、24 bit、Interleaved，关闭实时、额外处理和导出后操作。确认队列为空且收起，按钮是“导出音频”。收起只能隐藏列表，无法证明队列为空。来源不明请用户核实。严禁清空、添加或启动已有队列。无需模拟键鼠。Windows 选中文件名时，可由程序读取并核对现有名称。
4. **只读复查。** 在打开后的 120 秒内调用下行。从 `single_reviewed` 取回 `review_sha256`、`checks_required`、有效期。Windows 只匹配已验证的中文布局和固定区域，缩放、主题、窗口大小或选项不同可能被拒绝。Mac 只接受可核实的宿主控件。遇到 `locator_samples_verified=false`，保留宿主实际显示的时码，不要将它换算成精确采样点。无法确认定位器时停止。

```json
{"job":"<job>","plan_sha256":"<plan_sha256>","action":"review_single"}
```

5. **逐项确认后只提交一次。** 检查清单中每个键都必须有证据。不要把示例、接口回执、收起状态或默认值当成用户确认。不确定就停在本步。下面的伪代码仅说明如何组装请求，`observed` 必须来自本次独立检查。超过有效期只能在未提交时重新检查。

```python
required = review["checks_required"]
if not all(observed.get(k) is True for k in required):
    raise ValueError("请先核实缺少的设置，不提交")
request = dict(job=job, plan_sha256=plan_sha256, action="submit_single",
               review_sha256=review["review_sha256"],
               checks={k: observed[k] for k in required})
# 仅调用一次 cubase_mixdown_native，参数为 request。
```

6. **验收。** 返回 `submitted` 代表已收到命令回执。若为 `invocation_unknown`，发出命令后可能超时，只观察同一任务。此分支两种状态都允许调用下行，不可再提交。需要对照时每次都传同范围无损 WAV 的绝对路径 `reference`。若已有不一致，不可移除对照后宣称通过。

```json
{"job":"<job>","plan_sha256":"<plan_sha256>","action":"collect","wait_seconds":30}
```

遇到零字节、仍写入或未释放，继续观察同一个任务。若宿主已经完成而窗口状态无法复核，人工检查临时文件后只走离线验收。不要因为 `generation` 变化重发。Cubase 导出后可能重建混音通道。程序会复查同一进程、会话、项目窗口、输出、定位器、目录和文件。只有 `verified_file` 才表示新文件已经完整解码并写到指定位置。回执、技术验收、真实路由和听感要分别报告。禁止覆盖或清理其他成品。

### 附加映射只用于主控制器冲突

若 `check` 报 `factory_adapter_conflict`，保留原有设置。可直接走人工单次导出。如用户明确同意另行配置，关闭宿主后准备两条全新独占虚拟 MIDI 总线 `QQ Daddy MX To DAW` 和 `QQ Daddy MX From DAW`，Windows 可用 loopMIDI，Mac 可用 IAC。请勿占用原 Cubase 或 Nuendo 的端口。将包内 `Cubase MIDI Remote/QQ Daddy Stereo Out` 整个目录复制到用户文档目录下的 `Steinberg/Cubase/MIDI Remote/Driver Scripts/Local/Qing Audio/`。目标已有同名文件时停下，不要覆盖。无需改动系统安装目录。

同一个任务的 `check` 和 `launch` 都传 `"adapter":"dedicated"`。只有 `check` 通过才可按用户授权启动。检查不发送 MIDI。启动后仍要核对宿主回执，若映射丢失或未连接就停下。该备用脚本随包做过协议模拟，标准 CB 映射和独立实验映射均经过 Windows 测试，随包的独立 MX 端口配置仍待实机验收。切勿向陌生用户承诺已经完成其电脑上的配置。

**交付前**　只有 `verified_file` 才能报告目标文件通过解码。记录总线、定位范围及其精度、采样率、声道、长度、峰值和 SHA-256。未提供参照时就写明没有相消对照。人工参照存在差异时不能去掉参照当通过，需要核对插件随机性、抖动、自动化、编组、推子前发送、外部侧链、混响和 Delay 返回、延迟补偿、总线 EQ 与 Limiter。MP3 要另查编码帧差和尾音。实际试听头、中、尾，明确哪些是文件证据，哪些是宿主和试听证据。工具不会代关工程或删除文件，结束后只收尾本次专用测试实例。


## 直接用 CLI 的两种请求

`QQ Daddy CLI --project-api request.json`。预检请求为上面的参数加 `"op":"mixdown.preflight"`，去掉 inspect_dialog。文件验收请求如下，先确认它确由本次导出产生。离线验收不能追溯工程身份。

```json
{"op":"mixdown.verify","output":"D:/Session/Mixdown/Review.wav","left_seconds":0,"right_seconds":112,"sample_rate":48000,"encoding":"PCM_24"}
```

