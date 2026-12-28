# 15 · Studio One / Fender Studio Pro 原生 .song

涉及 RPP 双向迁徙、Logic 配速、SONG 模板音频或 Studio One / Fender Studio Pro 实时操作，先读 [第 17 篇 · 工程迁徙与实时控制](17-工程迁徙与实时控制.md)。已保存的文件优先走 CLI。只有用户明确要求控制正在运行的宿主时，才检查专用 MIDI 端口和控制器。

先确认用户要改一份已有工程，还是从其他格式新建工程。两种任务都可以直接处理保存的 .song，离线无需启动宿主、配置 MIDI 端口或截屏。正在运行的宿主不会同步这些文件改动。请音乐人先保存，改完交付新文件，原件保留。

| 任务 | 从哪里开始 | 成功条件 |
|---|---|---|
| 已有 .song 改个别音符 | 第 2 节，查 clip 和 note | 可写字段、目标值、非目标片段均已核对 |
| 已有 .song 改静音、速度、音频块、淡入淡出 | 第 2.1 节，查 track、tempo 或 audio | 回读新文件与可写状态，核对单位和未改的轨道 |
| 在原片段增删音符 | 第 3 节，替换该片段的完整音符列表 | 片段内原本需要保留的音符仍在 |
| MIDI、CPR、NPR、RPP、ACEP、DAWproject 或 WAV 转成原生 .song | 第 4 节准备匹配模板，含音频看第 17 篇 C | 新文件有相应音符，映射正确，检查迁徙说明 |
| .song 转回 CPR / NPR / MIDI / RPP / DAWproject | 第 5 节，使用已安装版 CLI | 音符、位置、拍速核对完，交给对应宿主复核 |
| 帮忙验证兼容性 | 第 6 节，在新目录运行随包脚本 | 区分文件检查、宿主打开和另存重开 |

## 1　选择一个入口

优先用本版 QQ Daddy CLI。Windows 执行 `"QQ Daddy CLI.exe" --project-api request.json`，macOS 用对应应用内 `Contents/MacOS/QQ Daddy CLI`。可换成 `--project-api -` 从标准输入读一份 UTF-8 JSON。每次一个请求。先查版本，1.5.19 的 .song 接口只读。

只拿到 ZIP，或电脑仍装着旧版时，解压到新目录。在该目录执行以下命令。使用 Python 3.10 或以上，Windows 可将 python3 换为 python。无需 pip。

~~~sh
python3 -I "QQ Daddy SONG.pyz" --version
python3 -I "QQ Daddy SONG.pyz" --project-api request.json
~~~

这个随包工具可独立编辑 .song、将 MIDI 转为 .song。传入 CPR 或 NPR 时，在命令末尾加 `--cli "本机 QQ Daddy CLI 的实际完整路径"`。它会调用该 CLI 在新临时目录提取 MIDI，核验后写入 .song，最后释放临时文件。此路径受 MIDI 时间精度限制。已装 1.5.32 的电脑请直接用本体 CLI 处理 CPR/NPR。所有路径都不经过 DAWproject。下文示例路径、ID、原值、哈希须换成本机实查结果。

## 2　已有工程，只改用户指定的音符

依次执行下列请求，每行一次。跟随 next_offset 翻到末页。先检查 summary 的 editable_parts、blocked_examples，再在 clip 返回的 song_edit 查看 can_apply、can_replace 和 reason。同名轨按 ID 区分，不能把查到的第一个同名轨直接当成目标。

~~~json
{"op":"summary","source":"/Music/Base.song"}
{"op":"query","source":"/Music/Base.song","kind":"clip","limit":100}
{"op":"query","source":"/Music/Base.song","kind":"note","limit":100}
~~~

同一份文件的 source_sha256 应一致。只有 writable 列出的字段能改。pitch 为整数 0 至 127。velocity 是大于 0 且不超过 1 的数，MIDI 力度 96 应填 96/127 的计算结果。content_start 是片段内从 0 开始的拍位，length 是拍数。对这里允许写入的片段，工程拍位等于片段 start 加 content_start。不能把秒、tick 或小节编号直接填进来。

假设要把首音从 60 改为 61，原值来自刚读出的 values.pitch。

~~~json
{"op":"apply","source":"/Music/Base.song","source_sha256":"替换为刚才的哈希","destination":"/Music/Base-Edit.song","changes":[{"id":"song/track1/clip1/note1","parameter":"pitch","expect":60,"value":61}]}
~~~

destination 用全新文件名，尽量与原件同目录以保留外部媒体关系。若 SHA、旧值、目标 ID 不符，先重读。没有变动的字段不提交。不要覆盖已存在的文件。成功后对新文件重新 summary 和 query，检查目标和其他片段。readback_verified 只确认文件内容，宿主打开与回放需另验。

## 2.1　已有工程，改速度、静音、移动音频块或调淡化

先读 summary。看 editable_tempo、editable_mutes 和 editable_audio_events。数字表示可以编辑的对象数，不代表工程中的总数。再按下面的类型查 query。一次发一个请求，读到 next_offset 为空为止。

~~~json
{"op":"query","source":"/Music/Base.song","kind":"tempo"}
{"op":"query","source":"/Music/Base.song","kind":"track"}
{"op":"query","source":"/Music/Base.song","kind":"audio"}
~~~

| 目标 | 可以提交的 parameter | 提交前检查 |
|---|---|---|
| 乐器轨或音频轨静音 | muted | 布尔值 true / false。根据轨道 ID 和 channelID 定位，重名时先确认。写入器会一起核对关联通道。不要提交字符串 mute 或数字 1。 |
| 固定速度 | bpm | 只对可写的无音频模板或工程操作。主速度、已有速度包络与标准时间区域联动。含音频、速度曲线、非标准时间区域或不一致时，不强改。 |
| 移动或调整简单音频块长度 | start_beats、length_beats | 从工程零点计拍。第 2 小节首拍在 4/4 下是 4。不能越过素材尾端、交换事件顺序或交叠。 |
| 淡入、淡出 | fade_in_seconds、fade_out_seconds | 按秒填。100 ms 填 0.1。两端时长之和不得超过新时长。写 0 表示这一端淡化为零。 |

只提交在该行 writable 返回的名字。kind=audio 是查询别名，实际记录仍是 kind=event，使用原 ID。edit_reason、mute_edit_reason 说明只读原因。不要向未列为可写的字段试写。复杂音量包络、变速、共享素材、非零偏移、拉伸和变调先交回宿主处理。文件校验只检查媒体池记录，未证明原 WAV 仍在或能播放。

以下例子假设查询到的原事件从第 4 拍开始，长度为 2 拍，淡入淡出均为 0。把它移到第 6 拍并缩短到 1.5 拍，加 100 ms 和 200 ms 淡化。新建文件与原件同目录，避免相对媒体路径失效。每次都先取实际 id、expect 和指纹，不要照抄样例值。

~~~json
{"op":"apply","source":"/Music/Base.song","destination":"/Music/Moved.song","source_sha256":"替换为原件当前哈希","changes":[{"id":"song/track7/event1","parameter":"start_beats","expect":4,"value":6},{"id":"song/track7/event1","parameter":"length_beats","expect":2,"value":1.5},{"id":"song/track7/event1","parameter":"fade_in_seconds","expect":0,"value":0.1},{"id":"song/track7/event1","parameter":"fade_out_seconds","expect":0,"value":0.2}]}
~~~

另一个例子只给一条乐器轨静音。第三个例子只改变无音频工程的固定速度。两次分别从同一个原件生成不同副本。如需在前一份成果上继续改，请把上一份的 destination 当作新的 source，重新读取并使用新哈希。

~~~json
{"op":"apply","source":"/Music/Midi.song","destination":"/Music/Muted.song","source_sha256":"原件哈希","changes":[{"id":"song/track6","parameter":"muted","expect":false,"value":true}]}
{"op":"apply","source":"/Music/Midi.song","destination":"/Music/Tempo96.song","source_sha256":"原件哈希","changes":[{"id":"song/tempo1","parameter":"bpm","expect":120,"value":96}]}
~~~

对新文件重复查询，逐项核对。120 BPM 时 1 拍为 0.5 秒，上例新块的 start_seconds 应为 3，duration_seconds 应为 0.75。静音后同一行 muted 应为 true 并仍列于 writable。速度改为 96 后核对 bpm、已有 tempo_envelope_value 及 time_zone_end_seconds，并在宿主重开检查拍线。标准时间区域长度依模板而异，别把演示模板的 395 秒当作固定值。

## 3　增删或重排音符

仅在 can_replace 为 true 时使用 `song.replace_notes`。逐页收齐这个片段的音符，保留未改的每一项，再按 content_start 升序提交最终完整列表。expect_count 是原数量。示例将两音片段改为三音，同一片段至少保留 1 个音符。实际工作请使用用户给出的内容。

~~~json
{"op":"song.replace_notes","source":"/Music/Base.song","source_sha256":"替换为刚才的哈希","destination":"/Music/Base-Three.song","parts":[{"clip_id":"song/track1/clip1","expect_count":2,"notes":[{"content_start":0,"length":0.5,"pitch":60,"velocity":0.63},{"content_start":1,"length":0.25,"pitch":60,"velocity":0.58},{"content_start":2,"length":0.5,"pitch":60,"velocity":0.63}]}]}
~~~

整段替换后重查 ID。遇到共用数据、循环、偏移、移调、包络、未知编码、越界或跨片段，按拒绝信息处理。优先在宿主的测试副本中把关联片段独立化，恢复普通音乐时间片段，再保存重查。不要删掉原作品的演奏数据绕过保护。

## 4　直接生成 .song

1. 核对含有效音符的源轨数量。可以用离线 transfer_inspect 或按轨统计音符。模板由目标宿主保存一次，之后可复用。同一个模板里的每条乐器轨都要有独立的 MusicPart，按轨道顺序一一对应。空白无音符的 .song 无法提供片段结构。不要拿正式作品做模板，模板中其他设备、轨名和设置会保留在输出里。
2. 没有模板时，在新目录执行 `python3 -I "QQ Daddy SONG.pyz" --make-seed Seed.mid --tracks 2`，数字换成实际轨数。用 Studio One 或 Fender Studio Pro 打开 Seed.mid，保持 4/4、120 BPM，不必加载音源，另存为 Seed.song 并关闭。确认每条乐器轨都有一个从第 0 拍开始的普通片段。最多可生成 64 轨起步文件。若宿主合并了轨道，先在宿主分开并另存。
3. 在图形界面选「迁徙工程」和「Studio One / Fender Studio Pro (.song) · MIDI + WAV」，点开始后选模板。后台可执行下面的请求，或使用命令行选项 `--source Input.mid --format song --song-template Seed.song --output Output`。建议用 summary 查询模板哈希并一并提交。

~~~json
{"op":"transfer","source":"/Music/Input.mid","format":"song","song_template":"/Music/Seed.song","output_dir":"/Music/Output"}
~~~

4. 查 result.project、track_mapping、extended_parts、midi_notes、warnings、partial。默认以首段速度写入，源变速按实际时间换算到固定拍速。多片段按起点和范围匹配，最后一个片段可延长。发生重叠、跨段、空隙、未匹配片段时请换用每轨一个独立长片段的模板。
5. 音符迁徙保留音高、起点、时长和力度。含简单 WAV 的迁徙用本机 1.5.32 CLI，每条音频轨准备一个独立 WAV 占位，按顺序匹配，带上输出的 Media 文件夹。便携工具仅用于迁入音符。音色、CC、通道、演奏法、效果器、混音、路由和自动化不能随这条路径还原。新工程需要在宿主分配音源。检查模板设备是否合适，再试听。

## 5　反向迁徙与 MCP

反向用已安装 CLI 的 `{"op":"transfer","source":"/Music/Base.song","format":"cpr","output_dir":"/Music/Output","presets_only":true}`，可换为 npr、rpp、dawproject 或 mid。来自 SONG 的 MIDI 只写音符。1.5.32 本体转 CPR/NPR、RPP 或 DAWproject 还可迁徙工程目录及其子目录中能准确匹配的单声道或立体声 WAV、简单事件的位置、时长、淡入淡出时长及可核实的音频轨静音。直接引用源 WAV 的输出应随附源媒体，DAWproject 则检查包内媒体。未重建乐器轨静音、插件、复杂包络、循环或场景。比较时以拍为单位，CPR/NPR 的 start_tick 和 end_tick 先除以回复的 ppq，.song 注意加回片段起点。检查实际播放所用轨道和音色。

检查 result.partial、result.song_audio（若存在）的 total、migrated、skipped、examples 及 warnings。跳过素材时必须告诉使用者缺了哪些项。素材在外盘或工程目录外时，先在原宿主收集媒体到测试工程内并另存，再重新核对。不能按同名直接替换。便携工具自身不输出 CPR 或 NPR。

1.5.32 的文件型 MCP 可用 project_summary、project_query、project_apply_copy。整段替换用 CLI。做迁徙时先 transfer_formats、transfer_inspect，再 transfer_project。输出 song 时传 source_sha256、song_template、song_template_sha256、output_dir 和 format。模板指纹来自 project_summary。它们都处理磁盘上的文件，不控制正在运行的 Studio One。Fender Studio Pro 和普通 Fender Studio 不能混用。

## 6　跨机验收

只使用自建测试文件。随包脚本不操作宿主，不上传数据。详见下面三步。若使用方只想处理已有工程，无需跑联测。

~~~sh
python3 -I song_recheck.py prepare "SONG-Test"
python3 -I song_recheck.py run "SONG-Test"
python3 -I song_recheck.py verify "SONG-Test"
~~~

- prepare 在新目录生成测试输入。在获准操作的宿主内分别打开 Seed.mid、Seed2.mid 并另存为 Seed.song、Seed2.song，保持 120 BPM、4/4、一轨和两轨。再新建 48 kHz、120 BPM 的空工程，将 Pulse.wav 放在单声道轨的第 4 拍，保留原长 1 秒，使用音乐拍位，不加淡化。另存同目录的 Audio.song。关闭三个工程。
- run 的 Edit、Transfer、Long、Multi 检查改单音、迁徙两音、扩展到三音和两轨写入。Tempo96 检查跨速度，Mute 检查静音。AudioFade 检查 100 和 200 ms 淡化。AudioMove 检查移至 3 秒并缩短至 0.75 秒。在宿主逐份核对通过文件检查的测试副本，另存到 Evidence 子目录并保留原文件名，关闭再重开。不要复制文件代替宿主另存。
- verify 核对另存内容。只回传 SONG-run.json、SONG-verify.json 和简短的实际观察。写明宿主名称、版本、系统和芯片，以及逐项打开与重开的情况。脚本无法证明宿主已打开或重播。missing、Error、identical_bytes 要分别报告。若需重试请用新目录。不要提交个人工程、音色、路径、截图或音频。

历史证据来自两位不同用户的 Fender Studio Pro 8.0.3 和 8.1.2 旧联测脚本，仅覆盖一轨两音。1.5.21 用第二位用户的单项对照做了文件验证，待本版在各宿主重开。不能据此认定 PreSonus Studio One 6/7 已实测。
