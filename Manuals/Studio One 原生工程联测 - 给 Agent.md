# QQ Daddy 1.5.21 · Studio One / Fender Studio Pro 原生 SONG 联测

**给收到 ZIP 的 Agent**　请你执行测试，最终把一份脱敏结果 ZIP 交给用户。不要让用户逐条操作。只用这个包创建的合成素材，保留现有工程、宿主设置和安装。用户如果只要求阅读，先解释用途。用户要改自己的工程时直接读[第 15 篇](15-Studio%20One%20原生工程.md)，无需先跑联测。

## 一、先生成测试材料

1. 全部解压，在解压目录打开终端。需要 Python 3.10 或更高版本，Windows 可把 python3 换成 python。工具只用标准库，无需安装 QQ Daddy、MCP 或 MIDI 端口。
2. 确认本机宿主及准确版本。PreSonus Studio One、Fender Studio Pro 和普通 Fender Studio 要分开记录。只在获准且不打断他人工作时操作测试宿主。避免打开任何现有作品。
3. 执行下列命令。版本应为 1.5.21。SONG-Test 必须是新目录。不要在旧目录反复重试。

~~~sh
python3 -I "QQ Daddy SONG.pyz" --version
python3 -I song_recheck.py prepare "SONG-Test"
~~~

## 二、请用宿主保存三个小工程

全程使用本机宿主原生 .song 格式。保持默认结束标记、固定 120 BPM 和 4/4 拍。每份另存后关闭。不要经 DAWproject 中转。拍位从工程零点起算，第 4 拍指第 2 小节的第 1 拍。

| 保存到 SONG-Test 目录 | 操作 |
|---|---|
| Seed.song | 在宿主中新开 Seed.mid，保留一条未静音乐器轨、一个独立片段和两个音符，片段从第 0 拍开始。无需音源。 |
| Seed2.song | 新开 Seed2.mid，保持两条独立乐器轨，每轨一个独立片段。 |
| Audio.song | 新建空工程，设为 48 kHz。导入生成的 Pulse.wav 到唯一一条单声道音频轨，使用音乐拍位，把事件起点放到第 4 拍，保留完整 1 秒，即 2 拍。不要剪切、拉伸、加淡化或变调。 |

如果无权操作宿主，只请用户协助宿主保存和重开环节。哪份缺失就如实报告，继续能跑的项目。脚本不会替你控制宿主。不要拿别人的工程顶替模板。

## 三、执行并核对八项

~~~sh
python3 -I song_recheck.py run "SONG-Test"
~~~

查看 SONG-run.json。只对 file_match 的文件执行宿主核验。先确认无警告或修复提示，再按下表检查，逐份用宿主**另存**到 SONG-Test/Evidence/，保持同名。关闭并重开另存件，再核实一次。不要复制文件冒充宿主另存。

| 新工程 | 检查目标 |
|---|---|
| Tempo96.song | 速度显示 96 BPM，两个音的起点仍为 0 和 1.5 拍，第二个音的绝对起点应为 0.9375 秒。重开后速度没有回到 120。 |
| Mute.song | 唯一乐器轨及关联通道静音，两个音符保留，原模板仍未静音。 |
| AudioFade.song | 事件从第 4 拍起，长 1 秒。检查两端的可编辑手柄，淡入 100 ms、淡出 200 ms。 |
| AudioMove.song | 起点第 6 拍，时长 1.5 拍，即 3.000 至 3.750 秒。原始 WAV 仍长 1 秒。 |
| Edit.song | 第一音从 60 改为 61，第二音仍为 60。 |
| Transfer.song | 一轨两个音，音高都是 65，起点为 0 和 1.5 拍。 |
| Long.song | 三个音，第三音从第 4 拍开始，末尾未截断。 |
| Multi.song | 两轨各两个音，第一轨音高 65，第二轨 66。 |

~~~sh
python3 -I song_recheck.py verify "SONG-Test"
~~~

## 四、只交付一份结果 ZIP

请你在新位置创建 `SONG-反馈.zip`，只放 **SONG-run.json、SONG-verify.json、宿主实测.md**。最后一份由你写，记录宿主完整版本、系统版本、芯片，每项分列文件检查、宿主打开、另存、关闭后重开、实际观察和异常。每栏写通过、失败或未测。删去个人路径后摘录必要的错误信息。不要放工程、音频、截图、插件信息或完整日志，不自动上传。把 ZIP 路径交给用户。

- file_match 仅代表新文件读回正确。resaved_file_match 仅代表 Evidence 内的字段正确。脚本无法见证实际打开与重开。
- missing_template 或 missing_resave 表示缺输入。identical_bytes 需核实宿主确实另存过。generator_versions 仅提取文件内的版本号，可能沿用模板。实际宿主版本须单独记录。
- 如果有报错，记录具体阶段和项目，继续其他项目。不要为通过检查而修改脚本或改掉宿主的实际结果。
