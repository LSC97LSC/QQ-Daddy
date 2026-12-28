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

**支持范围**　Windows 和 Mac 的完整版、Lite 版均支持离线预检和导出后验收。实际混音由 Cubase 执行。首选前台人工单次导出。Windows Cubase Pro 14.0.41 有人工单次导出记录。两端的前台按钮试验尚未在真实 Cubase 导出窗口完成端到端验证。其他版本用人工单次导出。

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

## 直接用 CLI 的两种请求

`QQ Daddy CLI --project-api request.json`。预检请求为上面的参数加 `"op":"mixdown.preflight"`，去掉 inspect_dialog。文件验收请求如下，先确认它确由本次导出产生。离线验收不能追溯工程身份。

```json
{"op":"mixdown.verify","output":"D:/Session/Mixdown/Review.wav","left_seconds":0,"right_seconds":112,"sample_rate":48000,"encoding":"PCM_24"}
```

