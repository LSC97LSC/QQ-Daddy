# 第一次让 Agent 操作 Ableton Live

已有 .als 或要转入 Live 时先读[第 18 篇 · Live 编排离线处理](18-Ableton%20Live%20编排离线处理.md)。不要求启用实时控制。


先向用户说明需要哪一条连接。读取保存的 .als 可以离线完成。操作打开的 Live Set 需要宿主端组件。QQ Daddy 和 Producer Pal 可以单独使用，也可以并存。用户只想建轨、加载插件或编写 MIDI 时，可以只配 Producer Pal。

## 先做只读检查

先在当前会话查找 QQ Daddy、Producer Pal 两个 MCP 服务，分别查看工具清单。不要把服务已注册、端口有监听或离线能读文件当作连上了当前工程。先说明缺哪项，给用户下一步，完成后继续原任务。不要仅回复“不支持”。不自动安装第三方、不覆盖用户脚本、不退出 DAW。

有 Python 3.10 或以上时，解压本 ZIP，运行下面的可选检查。把两处路径替换为本机实际值。只诊断 QQ Daddy 时可省略 --producer-pal，只查 Producer Pal 时可省略 --cli 和 --library。检查脚本只读取安装文件、宿主状态、轨道和工具清单，不写工程，不启动 Live。缺少 Python 可直接按下面步骤操作。

```text
python live_check.py --cli "QQ Daddy CLI 的完整路径" --library "Live 设置里显示的 User Library 目录" --producer-pal
```

## 用 QQ Daddy 读现场、核对轨道、调音量

1. 使用已安装的 QQ Daddy CLI，加唯一参数 `--daw-mcp`，传输为 stdio。Windows 的 CLI 在所选安装目录，Mac 在 `QQ Daddy.app/Contents/MacOS/QQ Daddy CLI`。若当前对话没有 MCP 工具，检查客户端是否启用了该服务，重连客户端后再查。单独打开 QQ Daddy 窗口不会替 Live 启用扩展。
2. 请用户在 Live 的设置中查看 Library 页的 User Library 实际位置。它可能在自定义盘符。若已有兼容脚本，先验证。若缺失，向用户说明需保存并关闭 Live，将整个 `宿主扩展/Ableton Live/AbletonMCP` 文件夹复制到用户库的 `Remote Scripts` 下。Windows 从本体安装目录取，Mac 从 `QQ Daddy.app/Contents/Resources` 取。没有 Remote Scripts 可手动新建。核对最终路径 `User Library/Remote Scripts/AbletonMCP/__init__.py`，防止重复套一层。保留已有脚本和控制表面。
3. 重开 Live，在设置的「Link、Tempo 和 MIDI」或「Tempo & MIDI」页，找空闲控制表面槽位选择 AbletonMCP。输入、输出可留 None。无需 loopMIDI。参阅 [Ableton 官方脚本安装说明](https://help.ableton.com/hc/en-us/articles/209072009-Installing-third-party-remote-scripts)。
4. 用 QQ Daddy 服务依次调用 `list_hosts {}`、`host_status {"host":"Ableton Live"}`、`list_channels {"host":"Ableton Live"}`。核对应答 active、速度和轨道名。若只需看设备已公开控件，可用 `read_device_controls {"host":"Ableton Live","index":0,"device":0}`，两个索引从 0 开始，先确认目标确实存在。
5. 该适配器的现场写入仅限通道音量。先 read_channel 获取 name、target、当前 volume 与 revision，按当次 tools/list 的 set_channel 结构提交归一化音量值。不要把 dB 数直接传进去。改后重新读取。重名、换工程、请求超时都应先停写核对，防止重复操作。

## 用 Producer Pal 在 Live 中创建轨道、加载 VST3、写入 MIDI

这是 Adam J. Murray 维护的独立项目，需要另行安装。先查看 [项目主页](https://github.com/adamjmurray/producer-pal)、[Codex 安装步骤](https://producer-pal.org/installation/codex-cli) 和 [工具表](https://producer-pal.org/features/tools)。按现场版本核对。当前官方说明要求 Live 12.3 或更新及 Max for Live，推荐 12.4 或更新。不要假定用户已有 Max for Live 许可。不要让用户为离线读取 .als 安装它。

1. 如果已连通，直接复用。否则请用户从官方来源取得 Producer_Pal.amxd，在 Live 用户库「Presets → MIDI Effects → Max MIDI Effect」里放好设备，拖到当前工程的一条 MIDI 轨。确认显示 Producer Pal Running。按设备的 Finish installation 完成配套 Remote Script 安装，在保存工作并重启 Live 后，给 Producer Pal 另选一个控制表面位置，输入和输出为 None。已有的 AbletonMCP 槽位保持原样。
2. 对 Codex，官方也提供 npx 安装和重连方式。已加载设备时可在用户同意后按官方说明将以下独立 HTTP 服务配置合并到客户端。已有同名配置先检查，不要重复注册。重连客户端。直连 HTTP 时如果先打开了客户端，再加载设备，需重新连接。

```toml
[mcp_servers.producer-pal]
url = "http://localhost:3350/mcp"
```

3. 在 Producer Pal 服务上调用 tools/list、ppal-connect 和 ppal-read-live-set，核对当前工程。根据实际 schema 查找建轨、浏览插件、创建设备、创建片段的工具。常见顺序为 ppal-create-track → 浏览插件 → ppal-create-device → ppal-create-clip。按现场返回的轨道路径定位，不照搬其他工程的 t2。若浏览工具提供 list-plugins，按 action="list-plugins"、deviceKind="instrument"、format="VST3" 查，普通搜索未必接受 format。只加载本机已安装且 Live 已识别的插件。
4. 按用户要求选择编曲区或 Session。写入前核对拍号、起点、时长和目标。用 ppal-read-device 与 ppal-read-clip 回读插件、片段位置、音符数和音高，检查轨道录音准备状态是否发生意外变化。只看到 Device On 时报告公开范围，按该版本的参数配置或托管支持处理。不得把回读成功说成已经试听、保存或重开验证。
5. 若两条连接并用，只让一方执行同一写入。另一方可核对轨道名和数量。发现目标不一致先停写。不能仅根据轨道数认定插件或 MIDI 已写入。

## 对用户说清楚当前缺哪一步

- 10013 或 Permission denied。先确认当前客户端有权访问本机回环端口。不要让用户关闭防火墙或安全功能。
- 9877 未响应。核对 Live 已打开、实际用户库中的脚本、控制表面和重启情况。3350 通不代表 9877 通。
- 3350 未响应。核对本工程已加载并运行 Producer Pal 设备，检查其实际端口、客户端 MCP 配置和会话。9877 通不代表已能写 MIDI。
- 只需离线操作。使用 QQ Daddy 的 project_formats 等工具，依具体格式说明读写范围。无需连接任何实时端口。
