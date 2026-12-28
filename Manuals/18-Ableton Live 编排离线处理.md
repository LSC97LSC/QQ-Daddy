# 18 · Ableton Live 编排离线处理

## 先判断任务

用户要处理已保存的 .als 时，直接使用 QQ Daddy CLI。无需启动 Live、配置端口或安装第三方桥。只有用户明确要求改变正在运行的 Live 时才转第 01 篇。要听设备、乐器、发送和总线的最终结果，请在 Live 导出。不要把下面的片段试听当成缩混。

第一次接手可用本包的独立自检，先解压 ZIP。在命令行把占位符换成实际绝对路径，Windows 可用 py -3 代替 python3。

    python3 live_arrangement_check.py --cli "QQ Daddy CLI 的绝对路径" --out "可写的临时文件夹"

只创建合成工程，核对轨道、音符、标记、试听和 RPP 往返。脚本结束会清理自己的临时目录。host_open_verified=false 表示还没由 Live 打开核实。自检失败先检查安装的 CLI 是否与指南同版，再贴错误和版本。无需音乐人的工程。

## 1 先拿身份，再看具体对象

每次把一个 JSON 对象通过 UTF-8 标准输入送给 **QQ Daddy CLI --project-api -**。Windows 调用带空格的程序路径要加引号并用 & 启动。也可将 JSON 另存为 UTF-8 文件，使用 --project-api 后接该文件的绝对路径。下文用 /work 举例，全部路径换成实际绝对路径。不要照抄示例 ID、哈希和旧值。

    {"op":"summary","source":"/work/A.als"}
    {"op":"query","source":"/work/A.als","kind":"track","limit":100}
    {"op":"query","source":"/work/A.als","kind":"clip","track":"AudioTrack-2"}
    {"op":"query","source":"/work/A.als","kind":"note","track":"MidiTrack-1"}

记下 summary.source_sha256。query 只读 items，next_offset 有值时继续传 offset。track 是轨道标识。id 是一条记录的定位符。note 用 values.clip_id 归属到片段，values.note_id 是片段内部编号。只读编排，不能把 Groove Pool、Session 或重复演奏的循环误算成额外音符。自动化点用 kind=automation 或 tempo。位置按拍，音符 Time 按片段本地拍，音频 offset 单位看 offset_unit。缺项再读 gaps。

## 2 按目标选择命令

- 改现有字段用 apply，每项只写 writable 内的键。expect 完整照抄 values 内的原值，布尔值不用引号。轨道可用 name、volume（线性增益）、pan（左负右正）、enabled。自动化接管时勿改静态值。片段可用 Value（名称）、start_beats、length_beats、disabled。音频有 gain、pitch（半音）、cents、offset、fade_in、fade_out 和 path。文件重连传现存绝对路径，核对时长、采样率和实际内容，同名不证明同一素材。普通音符可写 Time、Duration、Velocity、OffVelocity、IsEnabled。
- 每次写入用一个全新目标，尽量放在源文件旁保留相对媒体。每次另存后重新 summary 和 query，顺序变化会改变 id。不能把上一个文件的哈希或 ID 继续用在新副本。

    {"op":"apply","source":"/work/A.als","source_sha256":"替换哈希","destination":"/work/B.als","changes":[{"id":"node/8","parameter":"name","expect":"T1","value":"主唱"}]}

- 同一 MIDI 片段的增删和移调用 als.notes。以下两个对象分别展示批量增删改和定位标记。删除音符要同时给行 id 和原 note_id。若没有 NoteIdGenerator、片段含单音表情或编号异常，请在 Live 处理，保留原数据。只改力度无需走此命令。
    
    {"op":"als.notes","source":"/work/A.als","source_sha256":"替换哈希","destination":"/work/C.als","clip_id":"node/22","edits":[{"op":"add","pitch":65,"time":2,"duration":0.5,"velocity":82},{"op":"pitch","id":"node/33","note_id":1,"pitch":61},{"op":"delete","id":"node/34","note_id":2}]}
    {"op":"als.markers","source":"/work/A.als","source_sha256":"替换哈希","destination":"/work/D.als","edits":[{"op":"add","time":8,"name":"A段"}]}

标记用 kind=marker 查询。已有标记用 apply 改 Value 或 time。删除用 edits 中的 op=delete 并附 id、name、time。不得删除起播标记。

## 3 试听和迁徙

    {"op":"als.preview","source":"/work/A.als","source_sha256":"替换哈希","track":"AudioTrack-2","start":0,"seconds":3,"destination":"/work/试听.wav"}
    {"op":"transfer","source":"/work/A.als","format":"rpp","output_dir":"/work"}
    {"op":"transfer","source":"/work/A.rpp","format":"als","als_template":"/work/空白占位.als","als_template_sha256":"模板摘要哈希","als_source_sha256":"原始文件哈希","output_dir":"/work"}

- preview 只接受一条音频轨，起点和长度用秒，最长 30 秒。输出双声道浮点 WAV，含片段增益及线性淡化，在推子和设备之前。Warp 按锚点变速重采样，独立移调、保调算法、曲线张力、插件及 MIDI 音源不在还原范围。检查返回值和文件，再对照相同范围。
- ALS 转出按首段速度定位，速度点间按线性 BPM 换算秒数。部分目标可带推子、声像、静音与简单包络。检查 live.skipped、pitch_omitted、partial、warnings 和媒体。若缺素材，请在 Live 执行“收集全部并保存”，把工程目录和 Samples 一起保留。禁止按文件名随意替换。
- 转入 ALS 先请音乐人用 Live 保存专用的 4/4 固定速度模板。每种轨道数量、排列顺序要分别与源文件中有内容的轨道匹配。每条轨上只有一个独立、启用、关闭循环的编排占位片段。音频占位关闭 Warp 和移调，MIDI 占位用普通音符。不要带自动化或 Session 音频。每轨合并成一个片段，音频空隙填静音，重叠请先分轨。只能继承模板设备和混音。交付整个新目录，包括 Samples。
- 交付时分别告诉音乐人文件回读、试听、Live 打开和实际回放各自的结果。请在 Live 复核起止、淡化、循环、首尾音符和缺失媒体，尤其是带 Warp 或变速的工程。
