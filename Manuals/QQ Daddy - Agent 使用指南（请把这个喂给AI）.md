# QQ Daddy · Agent 使用指南

这份指南写给第一次使用 QQ Daddy 的 AI Agent，目的是让你按音乐人的要求，在后台读取、创建和修改 DAW 工程，并核对交付的结果。

音乐人告诉你想改哪条轨、哪个参数、改成什么样。这份指南教你找到对应的工程文件和对象、调用 QQ Daddy、读回结果。音乐人只让你查看时，就报告查到的内容；要求修改时，将改动写入新副本，交付可打开的文件。音色、节奏和混音的取舍由音乐人决定。

例如，用户说「给我一个带旋律的 Cubase 工程」，你可以通过本机的 QQ Daddy CLI 直接写出含 MIDI 音符的 CPR，再从中读回音高和时间，无需启动 Cubase。用户要听乐器经过效果器之后的实际声音时，再进入宿主监听流程。只有网页对话、无法调用 CLI 的 Agent，可以准备请求，并明确告知用户哪一步仍需在本机执行。

**音乐人只需把本版的 `请把这个喂给agent.zip` 整个拖给 Agent，再说想做什么。** Agent 收到后解压，在本指南所在目录运行 CLI。用 `--project-api 读取音符.json` 可从随包的 `Melody.cpr` 读回三颗音符（MIDI 60、64、67）。要生成自己的工程，复制 `request.json`，将 `destination` 改为用户电脑上新的绝对路径，按要求填写音符，再用同一 CLI 执行和回读。下节也有从零开始的完整命令。

**遇到 Kontakt / NOIRE，先分清音乐人要做哪件事。** Lite 和完整版使用相同的下列接口。

| 音乐人的目标 | Agent 的第一个动作 | loopMIDI 的作用 |
|---|---|---|
| 新建含指定音色的 CPR | 给 `create_project` 的乐器轨提供 `template_project` 和 `template_track`。模板须已保存所需音色；普通 MIDI 轨可直接写音符。 | 离线写文件，无需端口。 |
| 读已保存工程中 Kontakt 公开的旋钮 | `instrument.list` 找实例，再用其 `track_id` 调 `instrument.parameters`。如需指定模块，传与该实例 CID 匹配的 `.vst3` 路径。 | 离线加载插件状态，无需端口。 |
| 在正在运行的 Cubase / Nuendo 里读写当前音源参数 | 先发 `{"op":"instrument.live.ports"}`。检查 Agent 的发送端口出现在 outputs、返回端口出现在 inputs，再在宿主选中乐器轨，用 `instrument.live.parameters` 核对目标。 | Windows 可使用 loopMIDI；macOS 可使用 IAC。安装或启动 loopMIDI 之后仍要检查端口和宿主的 MIDI Remote 脚本。详情见「首次配置端口」。 |

## 先看这里：直接把旋律写成 Cubase / Nuendo 工程

**用户说“给我写段旋律，做成 Cubase 工程”时，交付物是一个含可编辑 MIDI 音符的 `.cpr` 文件。** 由 Agent 根据要求编写音符，再用 QQ Daddy 的 `create_project` 直接写到磁盘。Nuendo 用同一接口，目标后缀改为 `.npr`。这一步无需启动 Cubase、Nuendo 或 QQ Daddy 的图形界面，也无需配置 MCP、loopMIDI 或 ARA。已经打开的 DAW 可以继续使用，Agent 另存文件即可。

**Windows 第一次运行：整段复制到 PowerShell 就能生成示例工程。** 下面会核对本指南对应的 CLI 版本类型，建立一个新文件夹，写出工程并读回音符。便携版可在程序目录打开 PowerShell，或把 `$env:QQ_DADDY_CLI` 设为 CLI 的完整路径。

```powershell
& {
    $ErrorActionPreference = 'Stop'
    $expectedEdition = 'QQ Daddy'
    $candidates = @($env:QQ_DADDY_CLI, (Join-Path (Get-Location).Path 'QQ Daddy CLI.exe'))
    $uninstall = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall'
    $key = '{82903194-D52C-4127-ACA4-CC925EC33C11}_is1'
    $dir = (Get-ItemProperty -LiteralPath (Join-Path $uninstall $key) -ErrorAction SilentlyContinue).InstallLocation
    if ($dir) { $candidates += Join-Path $dir 'QQ Daddy CLI.exe' }
    $candidates += "D:\Program Files\$expectedEdition\QQ Daddy CLI.exe"
    $qq = $null
    foreach ($path in ($candidates | Select-Object -Unique)) {
        if (!$path -or !(Test-Path -LiteralPath $path -PathType Leaf)) { continue }
        $state = & $path --check-runtime
        if (($LASTEXITCODE -eq 0) -and (($state | ConvertFrom-Json).edition -eq $expectedEdition)) {
            $qq = $path
            break
        }
    }
    if (!$qq) { throw "找不到 $expectedEdition 的 CLI，请核对实际安装或便携目录。" }
    $base = if (Test-Path -LiteralPath 'D:\Codex\Outputs') { 'D:\Codex\Outputs' } else { [Environment]::GetFolderPath('MyDocuments') }
    $folder = Join-Path $base ('QQ Daddy MIDI ' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
    $null = New-Item -ItemType Directory -Path $folder
    $project = Join-Path $folder 'Melody.cpr'
    function Invoke-Project($request) {
        $file = Join-Path $folder ($request.op + '.json')
        [IO.File]::WriteAllText($file, ($request | ConvertTo-Json -Depth 8), [Text.UTF8Encoding]::new($false))
        $response = & $qq --project-api $file
        if ($LASTEXITCODE -ne 0) { throw ($response -join ' ') }
        return ($response | ConvertFrom-Json)
    }
    $notes = @(
        @{start=0; duration=0.5; pitch=60; velocity=90}
        @{start=0.5; duration=0.5; pitch=64; velocity=84}
        @{start=1; duration=1; pitch=67; velocity=96}
    )
    $made = Invoke-Project @{op='create_project'; destination=$project; bpm=120; meter=@(4,4); tracks=@(@{type='midi'; name='Melody'; notes=$notes})}
    if (!$made.result.verified) { throw '工程写入未通过校验。' }
    $read = Invoke-Project @{op='query'; source=$project; kind='note'; track='Melody'; limit=32}
    if (($read.items.values.pitch -join ',') -ne '60,64,67') { throw '回读音高与示例不符。' }
    "已核对三个音符。工程在 $project"
}
```

| 音乐人想做什么 | Agent 的入口 |
|---|---|
| 给定拍速或风格，从零写一个带 MIDI 的新工程 | `create_project`。在普通 MIDI 轨的 `notes` 里写音符；可建多轨，也可让几个音符同时开始来写和弦。 |
| 修改已有工程里的 MIDI | 先对已保存的原件用 `summary`、`query`。依据目标音符的 `writable` 字段用 `apply` 另存，核对用户要求保留的轨道和音符；从零新建会丢失原编排。 |
| 从录音扒出 MIDI | 有音频输入时用 `transcribe`，详见下文「音频转 MIDI 与 ARA 谱面」。用户只给作曲要求时，可直接编写音符。 |
| 听到宿主里某个音源或效果器实际发出的声音 | 用户需要这一项时才走宿主播放和监听接口。普通 MIDI 轨存储演奏数据，试听时要路由到音源；要在新工程里沿用某个已保存音色，使用乐器轨的 `template_project` 和 `template_track`。 |

**第一个可运行的例子。** 下面是一小节 4/4、120 BPM 的旋律，三个音依次为 C、E、G，最后一个延长两拍。把 JSON 保存为 UTF-8 的 `request.json`。将 `destination` 换成用户实际选定的**绝对路径**，父目录须已存在，文件名须是新名字。普通 MIDI 轨无需用户提供模板。`start` 和 `duration` 都以秒计；固定速度下每个四分音符为 `60 / bpm` 秒。`pitch` 为 0–127，`velocity` 为 1–127。

```json
{
  "op": "create_project",
  "destination": "D:/Music/旋律练习-01.cpr",
  "bpm": 120,
  "meter": [4, 4],
  "tracks": [
    {"type": "midi", "name": "旋律", "notes": [
      {"start": 0.0, "duration": 0.5, "pitch": 60, "velocity": 90},
      {"start": 0.5, "duration": 0.5, "pitch": 64, "velocity": 84},
      {"start": 1.0, "duration": 1.0, "pitch": 67, "velocity": 96}
    ]}
  ]
}
```

**执行。** Windows 在所选版本的安装目录运行下面的 PowerShell 命令，把请求路径换成实际位置。默认安装目录为完整版 `D:\Program Files\QQ Daddy`、Lite 版 `D:\Program Files\QQ Daddy Lite`。macOS 同样使用 JSON 文件，将目标改为本机的绝对路径，并运行 `"/Applications/QQ Daddy.app/Contents/MacOS/QQ Daddy CLI" --project-api "/实际路径/request.json"`。

```powershell
& '.\QQ Daddy CLI.exe' --project-api 'D:\Music\request.json'
```

**回读后再交付。** 成功时检查退出码为 0、`result.verified` 为 `true`，取 `result.destination`。把下面请求的 `source` 设为这个实际输出路径，另存为 UTF-8 JSON，再用同一条 CLI 命令执行。例子应读到 3 个音符，`pitch` 依次为 60、64、67，力度为 90、84、96。将生成的工程完整路径发给用户，由用户打开试听。若 CLI 返回 `error`，按报错核对路径、字段和版本；需要改用宿主操作时先说明具体原因。

```json
{"op":"query","source":"D:/Music/旋律练习-01.cpr","track":"旋律","kind":"note","limit":32}
```

## 拿到一个已有的 Cubase 工程，如何在后台读写

以下示例对应 **1.4.58 的发布版 CLI**。可以先在随附的 `Melody.cpr` 上练习。它是一个真正的 Cubase 二进制工程，内有一条名为「旋律」的 MIDI 轨和三个音符。下载的 `request.json` 可以重建它，把其中的 `destination` 改到本机的新路径即可。它只需 MIDI 数据就能重建，试听时才涉及音源。

下载示例的 SHA-256 为 `43a31665969c2c94b48bd239d771581750ba81c896cdd6a118941dd8eba61b2e`，可用 PowerShell 的 `Get-FileHash -Algorithm SHA256 -LiteralPath .\Melody.cpr` 核对。这是下载件的指纹；在其他路径重新生成工程时，应核对轨道、时间和音符，不要求整文件哈希相同。

**先弄清要改的对象。** “调音量”可能指一颗音符的力度、一条 CC、一个音频块的增益、一条通道的推子或时间线上的自动化点。它们写在不同位置。音乐人只说“看一下”就查询和报告。如果目标对象、目标数值或范围不明确，展示查到的选项，请音乐人决定。

### 第一步：用一个本地调用函数读取工程

有终端的 Agent 可以直接运行发布包里的 CLI。下面是 Python 3 标准库示例；没有 Python 也可把同一个请求写入 UTF-8 JSON，用前一节的 PowerShell 调用。把 `QQ` 和 `P` 两行换成本机实际绝对路径。后面的 Python 小段沿用这里的函数。

```python
import json
import subprocess
from pathlib import Path

QQ = Path(r"D:/Program Files/QQ Daddy/QQ Daddy CLI.exe")
P = Path(r"D:/Music/Melody.cpr")

def ask(op, **fields):
    payload = json.dumps({"op": op, **fields}, ensure_ascii=False).encode("utf-8")
    p = subprocess.run([str(QQ), "--project-api", "-"], input=payload, capture_output=True)
    if not p.stdout:
        raise RuntimeError(p.stderr.decode("utf-8", errors="replace"))
    body = json.loads(p.stdout)
    if p.returncode or "error" in body:
        raise RuntimeError(body.get("error", f"CLI exit {p.returncode}"))
    return body

def rows(project, **filters):
    offset = 0
    fingerprint = None
    while True:
        page = ask("query", source=str(project), offset=offset, limit=100, **filters)
        if fingerprint is not None and page["source_sha256"] != fingerprint:
            raise RuntimeError("工程在分页读取期间变更，请重新查询")
        fingerprint = page["source_sha256"]
        yield from page["items"]
        offset = page["next_offset"]
        if offset is None:
            break

summary = ask("summary", source=str(P))
print(summary["ppq"], summary["counts"], summary["source_sha256"])
print(ask("track_tree", source=str(P))["tracks"])
```

`summary` 给出各类记录数量、每四分音符的 tick 数（PPQ）和文件指纹。`track_tree` 给出可编排的轨道和文件夹层级。`query(kind="track")` 用于找查询接口里的轨道 ID。遇到同名轨，请结合文件夹、轨道类型及事件核实。`query` 每页最多 100 行，`next_offset` 为 null 才读完。如有 `gap_count`，用 `gaps` 携带 `offset`、`limit` 分页读具体缺口。查到 0 个点只能说明这次查询没有返回点。

| 要找的对象 | 先查询什么 | 看哪些字段 |
|---|---|---|
| 当前 BPM、变速位置、拍号 | `kind="tempo"`、`kind="meter"` | `mode`、`fixed_bpm`、`bpm`、`curve_flag`、`tick`；拍号分子和分母 |
| 一颗 MIDI 音符 | `kind="note"`，按轨道、时间段筛选 | `part`、`channel`、`start_tick`、`end_tick`、`pitch`、`velocity` |
| MIDI CC | `kind="cc"`，再按控制器号、通道筛选 | `controller`、`channel`、`value`、`start_tick` |
| 音频事件和电平 | `kind="audio"`；静态通道用 `kind="channel"` | 音频块查看实际返回的时长、素材偏移、静音和增益；通道查看 `fader_db`、`pan` |
| 推子或插件的自动化 | 先查 `automation_lane`，再按返回的通道查 `automation` | `lane_id`、`name`、`target`、`tag`、`connection`、点数、点的位置和原值 |
| 乐器实例、音色和旋钮 | `instrument.list` → `instrument.parameters` | 乐器轨、`track_id`、`cid`、参数名称、ParamID、单位、显示值与可写状态 |
| 插入效果器 | `kind="channel", parameter="InsertFolder"` | 实际回包的完整字段路径、插槽名、Active/Bypass 及对应可写性 |

### 第二步：读取拍速、拍号，按要求改速度图

```python
tempos = list(rows(P, kind="tempo"))
meters = list(rows(P, kind="meter"))
for row in tempos:
    t = row["values"]
    print("tick", t["tick"], "模式", t["mode"], "有效 BPM",
          t["fixed_bpm"] if t["mode"] == 1 else t["bpm"], "曲线标记", t["curve_flag"])
for row in meters:
    m = row["values"]
    print("tick", m["tick"], "拍号", m["numerator"], "/", m["denominator"])
```

固定速度工程读 `mode=1` 的 `fixed_bpm`；启用速度轨时读 `mode=0` 的各个速度事件。阶梯变速时，位置之前最近的那个点决定当前 BPM。存在渐变曲线时，两点之间还需按曲线解释。以文件的 PPQ 换算拍子。示例工程 PPQ=480、4/4，从 tick 0 起第一小节占 1920 tick。变拍号、变速、工程小节偏移和音频素材偏移都可能影响定位，不能把全曲秒数一律乘以第一个 BPM。

以下例子专用于附带的小工程。假设用户要第一小节 120 BPM、第二小节起 96 BPM。写入阶梯速度图，并重新读取目标文件的拍号、速度和音符。

```python
dest = P.with_name(P.stem + "-tempo-01" + P.suffix)
clock = ask("set_tempo_map", source=str(P), destination=str(dest),
            source_sha256=summary["source_sha256"],
            tempos=[{"tick": 0, "bpm": 120}, {"tick": 1920, "bpm": 96}])["result"]
print(clock["output_sha256"], clock["checked_nonclock_records"])
print([r["values"] for r in rows(dest, kind="tempo")])
print([r["values"] for r in rows(dest, kind="meter")])
print([(r["values"]["start_tick"], r["values"]["pitch"]) for r in rows(dest, kind="note")])
```

`tempos` 替换**整张**速度表并启用速度轨，省略 `meters` 会保留原拍号表。只改拍号时可只传 `meters=[{"tick":0,"numerator":3,"denominator":4}]`。每张传入的表从 tick 0 开始，后续位置严格递增。现有工程如果只改一个已有速度点，优先核对该行 `writable` 是否含 `bpm`，可写时用下节的 `apply`。不要为改一个点而拿示例的两行覆盖整首曲子；当前 `set_tempo_map` 写出阶梯点，用户要求保留的渐变段需另行核对。

### 第三步：写 MIDI、改已有音符、读取和修改 CC

**从零写音符**用第一页的 `create_project`。每颗音符有 `start`（秒）、`duration`（秒）、`pitch`（MIDI 编号）、`velocity`（1–127）。和弦的音可用相同起点；空拍由相邻音符间的时间差表达。**编辑已有工程**时，`query` 中的 `start_tick`、`end_tick` 是工程 tick。用轨道、片段、MIDI 通道、音高、时间位置共同定位。支持 `from_tick` 含起点、`to_tick` 不含终点。

下面把随附样例里 tick 0 的 MIDI 60 从力度 90 改为 71。数值为演示输入。函数还可用于下文已确认的 CC、推子和自动化点。所有写入都绑定本次读取的指纹和该字段原值，使用同目录、同扩展名的新文件名，并从输出重新查询。

```python
def set_existing(project, fingerprint, row, field, value, destination):
    if field not in row["writable"]:
        raise ValueError(f"{row['id']} 没有公开可写字段 {field}")
    result = ask("apply", source=str(project), source_sha256=fingerprint,
                 destination=str(destination),
                 changes=[{"id": row["id"], "parameter": field,
                           "expect": row["values"][field], "value": value}])["result"]
    saved, = rows(destination, id=row["id"])
    print(result["changes"], "回读", saved["values"][field], result["output_sha256"])
    return saved

first, = [r for r in rows(P, track="旋律", kind="note", from_tick=0, to_tick=1)
          if r["values"]["pitch"] == 60]
set_existing(P, summary["source_sha256"], first, "velocity", 71,
             P.with_name(P.stem + "-velocity-01" + P.suffix))
```

如果匹配到零行或多行，先报告查到的片段和通道，再缩小范围。改音高用 `pitch`。挪动原生音符的 `start_tick` 后先读回新的音尾；若还需独立改 `end_tick`，以该副本为源重读，再写下一份。当前接口对同一原生音符的起点与终点要求分两次验证。同一次需要改多颗已有音符时，`changes` 可以提交多行，各行使用自己的 ID 和原值。

**CC 的定位。** 例如用户说“找出第一小节里第 1 通道的表情控制点”，将轨名换成目标轨：

```python
for r in rows(P, track="旋律", kind="cc", from_tick=0, to_tick=1920):
    v = r["values"]
    if v["channel"] == 1 and v["controller"] == 11:
        print(r["id"], v["part"], v["start_tick"], v["value"], r["writable"])
```

CC1、CC7、CC11、CC64 一般分别表达调制、通道音量、表情和延音踏板。具体由接收乐器如何解释，须以该音色的映射为准。用户指定某点的新值后，取该行交给 `set_existing(..., "value", 新值, 新文件)`。常见范围是 0–127，某些原生记录的高精度表示只支持读取；以该行 `writable` 为准。`query(kind="pitch_bend")` 和 `query(kind="program")` 分别查弯音与音色切换。键位切换也可能只是普通 MIDI 音符，需有用户提供的音色映射才能赋予技法名称。三音示例没有 CC，查到空列表是预期结果。

**已有事件和新增事件有不同入口。** 本版 `apply` 修改已存在记录。1.4.58 未提供向任意现成 CPR 的指定 Part 追加任意音符、全新 CC 点或全新自动化点的通用公开命令。`create_project` 的 `notes` 用于新工程。若用户需要的是原工程中的新增事件，要说明这处限制，和用户确认是否接受可导入的标准 MIDI 或经验证的其他编辑途径，不能拿从零生成的小工程冒充原工程的修改版。

### 第四步：找推子音量、音量自动化及插入插件

1. **先区分静态和随时间变化。** `rows(P, track=轨道, kind="channel")` 的 `values.fader_db` 是通道推子静态值，单位 dB。`kind="audio"` 中的事件增益只作用于相应音频块。MIDI 力度和 CC7/CC11 则发送给音源。要改用户画在时间线上的音量包络，查自动化通道和点。
2. **列出自动化通道。** 下面的函数返回目标轨所有 lane，连空 lane 也可以辨认。结合名称、目标设备、连接和点数定位。如果原生记录只返回编号或空名称，用同一实例已知的命名自动化，或让宿主保存一对只改变目标参数的测试文件来建立对应。不要根据“第一条 lane”、单独的 tag 或数值看起来像音量就下笔。
3. **取得该 lane 的点。** 候选 `lane` 是子串搜索，按完整 `lane_id` 再过滤一次。点的位置可能是 `start_tick` 或 `start_seconds`。记录的 `value` 往往在 0–1；它和面板 dB 的换算取决于目标参数。用户指定 dB 时应确认映射，有原始参照值时才按对应关系写。

```python
def lanes(project, track):
    result = list(rows(project, track=track, kind="automation_lane"))
    for r in result:
        v = r["values"]
        print(v["lane_id"], v["name"], v["target"], v["tag"], v["connection"], v["point_count"])
    return result

def points(project, track, confirmed_lane_id):
    return [r for r in rows(project, track=track, kind="automation", lane=confirmed_lane_id)
            if r["values"]["lane_id"] == confirmed_lane_id]

# 先查看目标轨的通道目录。将目标工程、轨道和 lane 换为实际查询结果。
available = lanes(P, "旋律")
```

取得确切目标后，用 `points(P, 轨道, 已确认的lane_id)` 查看点的位置、原值和 `writable`。音乐人指定哪一个点、改到多少后，才把该行传给 `set_existing`，字段用 `value`。需要移动已有点时，可写字段取该点实际返回的时间单位，并维持与相邻点的次序。曲线信息可读到 `shape`、`curve` 或 `curve_sha256` 时应保留。拿到只读点、空通道或无法定位的插件参数时，报告是哪一步缺数据。

例如音乐人指定某个已确认的自动化点，要改成原始归一化值，可用下面的函数。点 ID 和 lane ID 从上一步回包复制；当前代码精确匹配两者。这样即使同一时间有多条插件自动化，也只会改选定的那一点。

```python
def change_automation_point(project, track, lane_id, point_id, normalized_value, dest):
    fingerprint = ask("summary", source=str(project))["source_sha256"]
    point, = [r for r in points(project, track, lane_id) if r["id"] == point_id]
    return set_existing(project, fingerprint, point, "value", normalized_value, dest)
```

4. **枚举 Insert。** `rows(P, track=轨道, kind="channel", parameter="InsertFolder")` 返回平铺行，字段结构是 `parameter`、`value` 和布尔 `writable`，与普通行的 `values`、可写字段列表不同。先显示每个插槽的名称、状态和完整字段路径，区分整排 Bypass 与槽内 Active。有些插件状态只显示摘要。对于已确认且布尔 `writable` 为真的字段，构造 `changes` 时用本行的 `id`、`parameter` 和原始 `value` 作 `expect`，再用相同过滤条件复查。1.4.58 没有向任意 Cubase 原生 Insert 按插件名加载效果器的通用离线入口。若用户指定的是 QQ Host 机架里的插件，走后文的 QQ Host 接口。

### 第五步：调用已保存的音源，让新工程带着音色

**已有轨道，想动旋钮**：对原工程用 `instrument.list` 找音源实例，再用下一节的 `instrument.parameters` 和 `instrument.set`。普通查询的轨道 ID（如 `t2`）、乐器接口的 `track_id`（如 `track-2`）、VST3 参数 ID、MIDI CC 号和自动化 lane ID 各有用途。始终从对应请求的回包取值。

**新建工程，想让写好的 MIDI 在某个音色上演奏**：选取用户有权使用、已经保存好乐器与音色的 CPR/NPR。先对模板调 `track_tree` 和 `instrument.list`，找到名称唯一的乐器轨。把磁盘路径填进 `template_project`，把准确轨名填进 `template_track`。下面假设一份模板有名为 `Keys` 的乐器轨。

```json
{
  "op": "create_project",
  "destination": "D:/Music/Keys-Demo-01.cpr",
  "bpm": 120,
  "meter": [4, 4],
  "tracks": [{"type": "instrument", "name": "Keys Demo",
    "template_project": "D:/Music/Instrument-Template.cpr", "template_track": "Keys",
    "notes": [{"start": 0, "duration": 0.5, "pitch": 60, "velocity": 90}]}]
}
```

核对 `result.verified`，再对目标文件调 `instrument.list` 比对插件 CID 和轨名，用 `query(kind="note")` 比对音符。需要核对某个旋钮时再查该实例的参数。模板克隆依赖受支持的原生轨道结构；若 CLI 返回 `unsupported MIDI input or device trailer`，换用已验证兼容、装载相同音色的模板，或向用户说明所缺模板。仅凭音源商品名或音色名不能从零重建私有状态。接收方要能实际试听，须有相应的插件、许可、采样库和有效输出。

### 工程结构、音频事件与能力边界

- **已有工程的轨道整理。** `track_tree` 返回层级和轨道 ID，`arrange_tracks` 接受工程指纹、新目标路径和完整的目标轨道树，可重排已有轨道、设文件夹、增加受支持的 WAV 音频轨。按实际返回的 ID 保留原轨、编组与次序，先读树再构造请求。此入口支持新增文件夹和音频轨；新增带 MIDI/乐器的独立工程用 `create_project`。
- **标记、和弦和编排。** 阅读 `summary.counts` 后按实际存在的 `kind` 查询。例如标记用 `marker`，和弦与音阶用 `chord`、`scale`。先从记录读取名称、ID、位置、长度和可写字段。有些和声记录只解出位置和载荷摘要；不能从摘要推断完整和弦名称。查询已有编排事件和重排轨道是两个操作。
- **区分普通 MIDI、音频和 ARA。** 音频块的素材起点与其摆在工程时间线上的起点是两项数据。普通 MIDI Part 用 `query(kind="note")`，已保存到 QQ Daddy ARA 的修订需定位到对应音频事件和谱面，再按后文读取。不能用旧的 MIDI 导出去代替该事件当前的编辑结果。
- **效果链和出声。** 参数读取可以离线。要知道乐器、插件、推子或声像处理后实际发出的声音，需要宿主正在产生信号，并从对应的监听点取音。后文列有 QQ Daddy、QQ Host 与 QQ ChainScope 的接口和取点位置。
- **对未覆盖的功能如实报告。** 工程里能看到某个对象，不等于发布版能任意重写它。1.4.58 的这套 CLI 没有任意创建插件自动化 lane、任意重接乐器多输出或通用离线编辑 Cubase VariAudio 分段的命令。只给出了状态摘要、缺少目标映射、校验报错时，交付只读结果和具体限制，不把工具外的手工操作写成产品能力。

**交付回执示例。** “已读取你的已保存工程。轨道〈名称〉，目标〈音符／参数／lane 与位置〉，原值〈原值及单位〉，按要求写入〈新值及单位〉。新副本〈完整路径〉，独立回读〈结果〉。待你试听〈仅限尚需确认项〉。” 如果只查没改，就列来源、轨道和读数。速度、音色、力度和混音的目标值由本次委托提供。

## Agent 如何读取和修改 Kontakt 乐器参数

### 遇到模板和插件标识报错时

- `Unmeasured native instrument class version` 表示 1.4.58 的克隆器未支持这条模板轨的原生结构版本。记录模板来自哪个 DAW 版本及轨名；有兼容模板时选用已存好同一音色的轨。切换完整版或安装 MIDI 端口不能解决此项。
- `Unknown field(s): plugin, plugin_path` 出现在新建乐器轨时，表示该请求只接受 `type`、`name`、`notes`、`template_project` 和 `template_track`。此处不能用插件路径或音色名代替模板。
- `Choose the installed plugin_path for this CID. Found: []` 表示自动查找没有在宿主缓存中得到可用的同 CID 模块。先记下 `instrument.list` 返回的 `track_id`、`plugin`、`cid`，在 **参数查询请求** 中指定对应的已安装 `.vst3` 模块。NOIRE 是音色名，应匹配工程实际保存的 Kontakt 插件类。
- `The VST3 module does not contain the preset class ID` 表示参数宿主未在所给模块中匹配工程记录的插件类。保留上述三个返回值、宿主版本及试过的模块路径供复核。若用户希望改为查看已打开工程里当前选中的乐器，另走实时流程，并说明结果来自当前宿主。

用户说“看一下这轨 Claire 有哪些旋钮”时，可以直接从已保存的 Cubase 工程（`.cpr`）、Nuendo 工程（`.npr`）或单个 VST3 预置（`.vstpreset`）读取 Kontakt 当前音色公开的参数。用户指定修改时，可以写入一个新副本并回读确认。这个流程无需启动 QQ Daddy 界面、打开 DAW、插入 QQ Daddy 插件，或给旋钮逐个映射 MIDI CC。执行读取的机器需要安装并授权工程实际使用的 Kontakt VST3 和相应音色库。

| 用户的意图 | Agent 应该用哪个入口 |
|---|---|
| 列出某轨当前音色有哪些参数、各是多少 | `instrument.list` 找到目标轨，再用 `instrument.parameters` 查询该实例 |
| 按旋钮名称修改已保存的工程 | 精确匹配离线查询返回的名称，使用该行的 VST3 ParamID 调 `instrument.set`，然后从输出文件回读 |
| 在打开的工程里立即看见变化 | 查询 `instrument.live.parameters`。先在同一实例核实实时槽位与实际旋钮的对应关系，再用 `instrument.live.set`。见下方 Claire 实测 |
| 换了 Kontakt 音色或换成其他 VST3 音源 | 对新的轨道和预置重新枚举。参数名称、编号和可写性都取自本次返回 |

### 从已保存的工程读参数，再按名称修改

每次调用向 CLI 的标准输入发送一个 UTF-8 JSON 对象，读取标准输出中的 JSON。Windows 例如 `"D:\Program Files\QQ Daddy\QQ Daddy CLI.exe" --project-api -`，自定义安装时换成实际路径。macOS 使用 `"/Applications/QQ Daddy.app/Contents/MacOS/QQ Daddy CLI" --project-api -`。发送 `{"op":"instrument.help"}` 可以检查已安装版本提供的操作。

以下请求依次演示“把钢琴轨 Claire 的 Color 改到归一化值 0.25”。路径为示例。先读取工程，再用真实回包替换示例中的标识。

1. **选定实例。** 请求返回 `source_sha256` 和 `instances[]`。用轨道名、`slot_name`、`plugin` 找到用户指的那一轨，取该行的 `track_id` 和 `cid`。工程里有多个 Kontakt 时，仅凭插件名无法确定是哪一架钢琴。

   ```json
   {"op":"instrument.list","source":"D:/Music/配乐.cpr"}
   ```

2. **查看音色参数。** 把下面的 `track-2` 换成上一步返回的轨道 ID。省略 `name` 可列出参数，按 `next_offset` 翻到末页。指定 `name` 是子串搜索，请在结果中精确匹配目标，检查 `id`、`value`、`display`、`unit`、`steps`、`read_only` 和 `hidden`。若名称未找到，可加 `"all":true` 检查插件公开的完整列表；插件没有公开的面板控件无法通过此接口修改。若有多个本地插件模块匹配，可传 `plugin_path` 指定实际的 VST3 模块。

   ```json
   {"op":"instrument.parameters","source":"D:/Music/配乐.cpr","track_id":"track-2","name":"Color"}
   ```

3. **另存用户要求的改动。** 复制返回的工程指纹、插件 CID 及匹配行的数字 `id`。本次测试的 Claire 返回 `Color` 的 ID 为 `0`。写入值范围是 0 到 1；用户说的是毫秒、分贝或档位时，先核对插件的显示值和量程。目标目录须已存在，目标文件须使用新文件名和与源文件相同的扩展名。如果工程在查询后又保存过，请重新枚举并核对参数。

   ```json
   {"op":"instrument.set","source":"D:/Music/配乐.cpr","track_id":"track-2","source_sha256":"替换为本次返回的工程指纹","cid":"替换为目标实例的cid","changes":[{"id":0,"value":0.25}],"destination":"D:/Music/配乐-Claire修订01.cpr"}
   ```

4. **验证并交付。** 检查 `verified` 以及 `changes[]` 中的 `name`、`before`、`requested`、`readback`。再对 **destination** 调用 `instrument.list` 和 `instrument.parameters`，确认新文件里同一轨、同一音色的参数值。告诉音乐人轨道、音色、参数、修改前后数值和可打开的副本路径。只要求查看时，完成第 2 步即可。

### 在打开的 Cubase / Nuendo 工程中实时控制

1. 在宿主中选中目标乐器轨。发送 `{"op":"instrument.live.ports"}` 确认端口。已配置的机器可以直接查询参数。虚拟 MIDI 总线负责传递控制消息，参数反馈来自宿主 MIDI Remote。
2. 发送 `{"op":"instrument.live.parameters","host":"Cubase","offset":0}`。每页检查 8 个位置，按 `next_offset` 翻页，最多覆盖宿主库的前 256 个位置。核对 `track`、`plugin`、`target` 和目标行的 `index`、`name`、`value`。实时 `index` 和离线 VST3 ParamID 属于不同接口，不可相互代填。
3. 需要实时写入时，把本次回包的 `host`、`target`、`index`、`name` 和原值 `before` 传给 `instrument.live.set`，`value` 填目标归一化值。切换轨道、插件或预置后重新查询；无法确认实时槽位对应哪个旋钮时，按名称编辑可走上面的工程副本流程。

**Claire 的已知问题（QQ Daddy 1.4.43）。** 在 Windows 的 Cubase 14.0.41、Kontakt 8、Claire 实例上，实时槽位 0 显示 `Attack`。写入后保存测试工程并从磁盘独立回读，实际改变的是 `Color`（VST3 ParamID 0）。归一化值从 0.75 改为 0.25，再恢复到 0.75，两次都已生效，两次接口却都返回 `Target changed before readback`。遇到该报错或超时，先重新查询轨道、插件和实际数值，确认写入结果后再决定下一步。按名称修改 Claire 的 Attack 时，不能依据这条实时标签写入。这个对应关系仅在该测试实例得到验证。Nuendo 此次已核对端口和脚本，宿主内的实时参数读写尚待验证。

**首次配置端口。** 已有两条专用虚拟总线时，可发送 `{"op":"instrument.live.configure","host":"Cubase","layout":"buses","a":"发送总线全名","b":"返回总线全名"}`，然后重新加载 MIDI Remote 脚本。Nuendo 的 `host` 填 `Nuendo`，两个宿主各用一对端口。

- **Windows 上的 loopMIDI 配置示例。** 开发机已为个人非商业用途安装 loopMIDI。曾为 Cubase 配置发送、返回端口 `QQ Daddy CB To DAW`、`QQ Daddy CB From DAW`，为 Nuendo 配置 `QQ Daddy NU To DAW`、`QQ Daddy NU From DAW`。每次接入先查当前机器的 `instrument.live.ports`。如果只列出实体设备，即使 loopMIDI 进程已运行，也要先核对专用总线是否已建立并可见。端口可见后再配置相应宿主的 MIDI Remote 脚本，重载脚本并查询选中的乐器。端口就绪也不能代替对目标轨和参数的回读。
- **其他 Windows 配置** 如已提供微软 MIDI Services 控制台，可使用 `{"op":"instrument.live.configure","host":"Cubase","layout":"paired","create_system_pair":true}` 建立专用端口对并安装脚本。旧系统使用适合当前用途的虚拟 MIDI 端口。
- **macOS** 在「音频 MIDI 设置 → MIDI 工作室 → IAC 驱动程序」使设备联机、建立两条总线，再使用 `buses` 请求配置实际端口名。读取已保存工程的参数可以跳过端口配置。

## DAW 开着时，怎样把当前工程交给 Agent

1. **音乐人先保存。** 在 DAW 里保存当前工程，窗口可以继续开着。把这次保存的工程路径交给 Agent。Agent 在后台读取磁盘上的这个版本；保存之后又做的改动，需要再次保存才能读到。本版支持的文件格式见下表。
2. **Agent 另存修改版。** 用户只要求查看时，直接报告读到的内容。用户要求修改时，通常保留原件，另存一个容易区分的新工程。例如，原件叫 `配乐.cpr`，修改版叫 `配乐-钢琴修订-02.cpr`。从新文件回读修改结果，把它的**完整路径**发给音乐人。
3. **音乐人打开新文件试听。** 原来开着的窗口仍然是原工程。用 Agent 给的路径打开修改版，试听并核对所改轨道或段落。满意就从新文件继续工作；不满意就继续用先前保存的原工程。

**可以直接发给 Agent：**

> 我已保存工程，路径是「……」。请在后台读取这次保存的版本，保留原件，把「……」改到一份新命名的工程副本里。请回读确认修改，然后把新工程的完整路径发给我，我会自己打开试听。

## 先判断用户要的是哪种结果

| 用户说 | Agent 的第一步 | 是否需要插件或打开 DAW |
|---|---|---|
| “我保存了，看看钢琴 MIDI 有没有重叠” | 普通 MIDI 轨用 `summary` 和 `query`。若音符改在 QQ Daddy 的 ARA 卷帘里，核对该音频事件保存的谱面修订 | 读已保存的数据可离线进行；不用点「连接当前谱面」 |
| “把这个 ACE 配乐工程移到 Nuendo” | 调 `transfer`，读取生成工程的位置和转换报告 | 主界面和 DAW 均可关闭 |
| “把这段吉他扒出来，放回工程核对” | 确认事件位置和工程速度，用 `transcribe` 生成可编辑谱面，再按 `revision` 修订 | 独立识别可离线；在 Cubase/Nuendo 事件里看卷帘用 QQ Daddy ARA |
| “听听 Kontakt 过压缩后现在是什么声音” | 枚举可用监听点，选定轨道和插槽位置，在宿主播放时取短音频 | 需要正在产生声音的宿主和目标信号上的监听点 |
| “让乐器轨直接演奏卷帘里刚改的音” | 在 ARA 点亮「MIDI 输出」，给接收乐器轨选择 MIDI 输入并开启监听 | 需要 DAW。宿主隐藏 ARA 的 MIDI 输出时，用通道插槽的「连接当前谱面」转发 |
| “把鼓拆成分轨，或把主唱和伴奏分开” | `stems.models` 查用途、模型 ID 和输出轨，再调 `stems.split` | 可离线调用本机已安装的模型，可选 CPU 或 GPU |

## DAW 与工程格式

下表列出本版可用的工程读写途径。**能读写已有工程的某些字段、能把整套工程迁徙到另一个格式、能在宿主中实时监听，是三项独立能力。** 编辑已有工程时以本次 `query` 的 `writable` 为准。

| DAW | 给 QQ Daddy 的文件 | Agent 可以交付什么 |
|---|---|---|
| ACE Studio | `.acep` | 转为 Cubase `.cpr`、Nuendo `.npr` 或 Steinberg 轨道存档 `.xml`。反向可从这三种 Steinberg 文件建立 ACE 工程。保留情况看回执 |
| Steinberg Cubase | `.cpr` | 可离线查询与修改支持的 MIDI、CC、轨道、混音及自动化字段，在新副本中回读；可与 ACE 双向迁徙。QQ Daddy ARA 可在事件内编辑。另有 Cubase 14 的 DAWproject 途径 |
| Steinberg Nuendo | `.npr` | 同一套 Steinberg 原生工程接口，输出新的 NPR；可与 ACE 双向迁徙，并在事件内使用 ARA。Nuendo 15 另有 DAWproject 途径 |
| PreSonus Studio One | 原生 `.song` 只读、`.dawproject`；接收 ACE 时可用 Steinberg `.xml` | 可直接查询已保存的 .song 轨道、剪辑和可识别的 MIDI 音符。已在 4.6.1、6.5.2、6.6.4 的原件验证。从 Studio One 6.5 起也可走 DAWproject。把 QQ Daddy 修改后的交换文件交回宿主。接收 ACE 轨道 XML 时在宿主用「文件 → 打开」 |
| Fender Studio Pro | `.dawproject`；接收 ACE 时可用 Steinberg `.xml` | 通过交换文件编辑；接收 ACE 轨道 XML 可用「Import Files」模板。涉及淡化、标记颜色或插件状态时需在宿主核对 |
| Bitwig Studio | 原生 `.bwproject` 只读、`.dawproject` | 可直接查询已映射的原生编排和片段内音符。 5.0.9 起支持该交换格式。可编辑已有音符、轨道名、静态混音参数、片段、标记和已映射的自动化点 |
| Ableton Live | `.als` | 可编辑已映射的音符起点、时值、力度、释放力度、启用状态及片段或定位标记名称。已核对 Live 12.3.6 样例 |
| Image-Line FL Studio | `.flp` | 支持 FL Studio **20** 的 Pattern 音符起点、时值、音高、力度、声像、微调音高和释放值。已核对 20.8.4 样例 |
| Cockos REAPER | `.rpp` | 可改轨道名、片段名及片段起点和长度。时间单位为秒 |
| LMMS | `.mmp`、`.mmpz` | 可改映射到的轨道名、静音、独奏、Pattern 起点和音符字段，支持压缩工程 |
| Ardour | `.ardour` | 可读已映射的 Region 位置与长度，可改播放列表内的 Region 名和普通 Location 标记名 |

**另外四款软件有厂商记录的交换入口。** Steinberg **Cubasis 3.7.1**、**VST Live 2.2** 和 **n-Track Studio 10.2.2** 列在 DAWproject 1.0 的支持名册里。**Fender Studio** 也能导出 DAWproject。拿到这些软件生成的 `.dawproject` 时可走同一个文件接口。这四款的原生工程读写和 QQ Daddy 插件宿主实测均未确认，Fender Studio 与 Fender Studio Pro 是两个产品。[DAWproject 官方支持名册](https://github.com/bitwig/dawproject#daw-support) · [Fender Studio 的导出说明](https://www.fender.com/articles/fender-studio/from-riff-to-release-studio-one-pro-guide)

`transfer` 当前接受的方向是 **ACEP → CPR / NPR / Steinberg XML**、**CPR / NPR / Steinberg XML → ACEP**。ALS、FLP、RPP、MMP、MMPZ、Ardour 和 DAWproject 走 `summary / query / apply`，生成同格式的新副本。Studio One .song 和 Bitwig .bwproject 的新增入口支持只读查询。Fender Studio Pro 可由用户用原生 .song 试验，普通版可用原文件或会话文件夹做格式诊断。Fender 两个产品尚缺原件验证。Logic Pro .logicx 和 Pro Tools .ptx 也没有已验证的原生编辑入口。MIDI 和 WAV 可交换音乐内容，不能据此承诺整个工程的路由或插件可还原。[Bitwig 与 Studio One 的交换说明](https://www.bitwig.com/stories/transferring-projects-between-bitwig-studio-and-other-daws-333/) · [Nuendo 的交换范围](https://www.steinberg.help/r/nuendo/15.0/en/cubase_nuendo/topics/exchanging_files_with_other_applications/exchanging_files_with_other_applications_dawproject_files_c.html) · [Fender Studio Pro 的格式说明](https://support.presonus.com/hc/en-us/articles/38331471997325-Fender-Unlimited-Site-Licenses-FAQ-s)

## 试用原生工程读取

在 Windows 试用包目录里运行 QQ Daddy CLI.exe。summary 读计数，query 可按轨道、记录类型和 ID 分页。把真实 .song 或 .bwproject 作为 source，按片段和轨道核对音符。要检查未知的 Fender 会话文件或文件夹，使用 native.probe。status 为 read 表示识别到实际映射的内容；unsupported_layout 或 unrecognized 表示尚未支持该布局。反馈报告包含格式特征、版本、计数或错误类别，可由用户选择是否分享。不要据此承诺原生写回或跨 DAW 转换。

~~~json
{"op":"query","source":"D:/Music/Cue.song","kind":"note","limit":10}
~~~

## 找到接口，先做一次只读调用

Windows 默认路径为 `D:\Program Files\QQ Daddy\QQ Daddy CLI.exe`。用户可能选过其他目录。下面的 PowerShell 会先查安装登记，再用默认目录。示例直接查询分轨模型，不打开主窗口，不下载模型。

```powershell
$installKey = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{82903194-D52C-4127-ACA4-CC925EC33C11}_is1'
$installDir = Get-ItemPropertyValue -LiteralPath $installKey -Name InstallLocation -ErrorAction SilentlyContinue
if (-not $installDir -or -not (Test-Path -LiteralPath (Join-Path $installDir 'QQ Daddy CLI.exe'))) {
    $installDir = 'D:\Program Files\QQ Daddy'
}
$qq = Join-Path $installDir 'QQ Daddy CLI.exe'
& $qq --check-runtime
'{"op":"stems.models"}' | & $qq --project-api -
```

macOS 默认 CLI 在应用包内。若用户移动过应用，请使用其实际路径。

```sh
qq="/Applications/QQ Daddy.app/Contents/MacOS/QQ Daddy CLI"
"$qq" --check-runtime
printf '%s\n' '{"op":"stems.models"}' | "$qq" --project-api -
```

每次 `--project-api -` 接收一个 UTF-8 JSON 对象。Windows 有中文路径时，推荐把请求保存为 UTF-8 的 `request.json`，运行 `& $qq --project-api request.json`，避免旧版 PowerShell 管道编码损坏路径。成功取标准输出的 JSON；失败取退出码及 `error`。工程接口使用 CLI；实时音频另有下文的 stdio MCP 入口。

## 读取、修改与交付工程

下面两次请求分别读取工程指纹与音符，路径替换成用户实际文件。`query` 有后续页时按 `next_offset` 继续。先核对轨道和事件，尤其要区分同名轨。

```json
{"op":"summary","source":"D:/Music/Scene.cpr"}
```

```json
{"op":"query","source":"D:/Music/Scene.cpr","kind":"note","offset":0,"limit":32}
```

修改用 `apply`。下例针对 DAWproject；把指纹、对象 ID、字段和旧值换成本次读到的值。`destination` 用同格式新文件名。完成后对新文件再做 `query`，确认目标值并报告交付路径。遇到指纹或旧值变化，说明期间有人保存过，需重新读取。

```json
{"op":"apply","source":"D:/Music/Scene.dawproject","destination":"D:/Music/Scene-02.dawproject","source_sha256":"<summary 返回的指纹>","changes":[{"id":"<query 返回的音符 ID>","parameter":"key","expect":65,"value":66}]}
```

迁徙工程可直接发以下请求。从 `result.project`、`result.ace_project` 或 `result.xml` 取实际生成路径，检查转换报告里的媒体引用、插件、自动化、总线和淡化提示。缺素材时先定位原采样；把降级或跳过的项目告诉制作人。

```json
{"op":"transfer","source":"D:/Music/配乐.acep","format":"npr","output_dir":"D:/Music/交付"}
```

## 音频转 MIDI 与 ARA 谱面

1.4.42 的 ARA 编辑器在音头下方显示力度柱。用户可打开「力度」并在柱子的横坐标上单击，或按 Ctrl+Shift 在音符上拖动。界面显示 1 至 127；谱面音符的 `volume` 为归一化数值，写入 MIDI 力度 80 时使用 `80 / 127`。核对修改时一并比较音符的力度、音高、起点和终点。工程仍打开时，用户可以关闭再打开编辑窗口，继续撤销或重做该片段最近 48 步操作。重新载入工程后，以工程已保存的谱面为准。

要让识别结果使用已有工程的时间坐标，请提供该工程的速度信息与目标音频事件的位置。`project_start_seconds` 是事件在工程中的起点，`source_offset_seconds` 是在原音频中的偏移。只选了音频的一段时，再加 `region_duration_seconds`。目标目录用尚不存在的新目录。

```json
{"op":"transcribe","audio":"D:/Music/Piano.wav","tempo_source":"D:/Music/Scene.cpr","project_start_seconds":0,"source_offset_seconds":0,"destination":"D:/Music/Piano-review-01","device":"auto","native_formats":["cpr"]}
```

- **读取独立谱面**：用 `{"op":"score.read","source":"D:/Music/Piano-review-01/Review.qqscore","offset":0,"limit":32}`。默认 B 是 QQ Daddy 的当前音符，`original:true` 可读原稿，实际保存过 Prism 参照时可传 `take:"A"`。`count` 是总数，`items` 是当前页。
- **修改与导出**：`score.edit` 传刚读到的 `revision`、音符索引及 `changes`，例如 `[{"op":"update","index":0,"pitch_midi":64}]`。编辑 Prism 参照时传 `"take":"A"`，每次改动写入 A 的独立修改稿。传 `"take":"A","original":true` 给 `score.read` 可读到识别原稿。Prism 通用、失真吉他和原声钢琴的 88 行原厂矩阵均可用 `score.pitch` 查询，行 0 对应 MIDI 21，相邻两帧间隔 24 ms。A 的 MIDI 导出也要指定 `"take":"A"`。可用 `destination` 保留修改前版本。重读新谱面的 `revision` 后用 `score.export` 指定 `.mid`、`.cpr` 或 `.npr` 目标。已有 MIDI 导出文件保留导出时的内容。
- **用户说“看刚在 ARA 里改的音符”**：目标是工程中对应音频事件保存的 QQ Daddy 状态。普通 MIDI 轨的 `query` 可能读到先前导出的快照。`score.read` 接收 `.qqscore`，不能直接传 `.cpr`。离线时按目标事件绑定定位已保存的 ARA 状态并核对谱面修订；只有外部旧谱面、无法确认事件归属时，报告缺口。无须额外插入通道插件或点「连接当前谱面」。
- **已有工程归档读取器时**：在已定位的 QQ Daddy ARA 文档流内识别 `QQSCORE1`（UTF-8 JSON）或 `QQSCOREZ`（gzip）。按文档流边界校验存储载荷的 SHA-256；压缩格式再校验解压长度。`qq-project-scores-1` 容器用 `regions[].modification` 对应目标事件的 modification ID，读取其 `score.revision` 和 `score.notes`。旧式单谱面可直接保存为根对象。若文件只有会话标识且没有完整谱面，改用确切对应的 `.qqscore` 或下述活动会话。1.4.39 的公共 CLI 没有把任意 CPR 直接传给 `score.read` 的一步命令。
- **Windows 宿主已打开时**：运行 `& $qq --prism-live panels` 和 `& $qq --prism-live sessions`。对照轨道、事件和区间，从已就绪的会话取 `session_id`，调用 `& $qq --prism-live snapshot <session_id>` 读取当前音符、工程时间与 `base`。要把修订交回原轨，核对音符绑定在该事件上，保存并回读目标工程。按轮次保留修改前后谱面、逐音差异和确认过的版本。

## 根据监听任务选择 QQ Daddy、QQ Host 或 QQ ChainScope

| 音乐人想做什么 | 用哪个入口 | 在哪里取信号 |
| --- | --- | --- |
| 听一条乐器轨经过整条效果链和推子后的声音 | QQ Daddy 普通 VST3 | 在目标通道推子后的最后一个插槽取音。要听包含声像、并行返回和发送混响的总效果，选择实际汇合这些信号的立体声编组或输出。 |
| 听 QQ Host 机架里第 3 个效果器处理前后的差别 | QQ Host Bridge 的插槽监听 | 在同一次播放里取这个插槽的 Before 和 After。即使机架有多个插件，也只需申请目标插槽。要把 Bridge 用作整轨末端监听，可把它放在推子后的最后一槽，取机架主链最后一个插件的 After。 |
| 工程没有 QQ Host，想知道 DAW 原生插槽里的压缩器改变了什么 | QQ ChainScope（插件护士） | 将 A Send 放在压缩器前、B Return 放在压缩器后，选择同一个 Group。在 B 取同一段 Dry 和 Wet，可以试听，也可以比较波形、频谱、电平和相位。 |
| 判断两条轨在什么时间、什么频段互相遮蔽 | QQ ChainScope 的 C/D Mixboard | 在已连接相应音源的 Overlay 中启用 Masking，点亮两路，采集同一时间窗的两路信号。 |

### QQ Host Bridge · 定位机架内的效果器

1. 在已配对的 QQ Host MCP 中调用 `list_bridges` 找到轨道，调用 `bridge_rack` 找到目标插件所在的主链或侧链。记下返回的 `bridge` 和 `instance`。Agent 也可以通过 QQ Host 管理机架内的插件和参数，具体操作以所连接版本列出的工具及音乐人的要求为准。
2. 调 `bridge_listen_start`，指定两个 ID、`mode:"both"` 和采样帧数，再播放目标段落。Before 和 After 来自同一次播放。Bridge 会按该槽报告的处理延迟补偿一次；比较这对信号时，额外减去一个 buffer 会造成错位。若宿主未给可靠的工程位置，仅作该插槽的相对比较。
3. 要试听，调 `bridge_listen_read`，按 `audioOrder` 区分两路。若还要测量，先查 `chainscope_capabilities`，可用时先对同一个 ticket 调 `bridge_listen_analyze`，最后再 read（成功读取后片段会释放）。这种配合只需安装插件护士的分析程序，工程内无需逐槽插入 QQ Daddy 或插件护士。

### QQ ChainScope · 在 DAW 自己的插槽间比较

使用 A Send → 待比较的效果器 → B Return 接线时，先在要读取的实例设置中点亮 **Agent MCP ON**。Windows 的 stdio MCP 配置如下。macOS VST3 的帮助程序位于 `/Library/Audio/Plug-Ins/VST3/QQ-A-Send-ChainScope.vst3/Contents/Helpers/QQChainScopeAgent`，启动参数同为 `--mcp`。

```json
{"mcpServers":{"qq-chainscope":{"command":"C:\\Program Files\\Common Files\\VST3\\QQ-A-Send-ChainScope.vst3\\Contents\\Resources\\QQChainScopeAgent.exe","args":["--mcp"]}}}
```

用 `chainscope_list` 找到已开放的实例，按角色、轨道和 Group 核对。用 `chainscope_inspect` 确认路由或读取现有计量。要听压缩器改变了什么，在 B 上调用 `chainscope_capture`，例如 `{"instance":"<B 的 ID>","buses":["dry","wet"],"duration_ms":1000}`。用同一片段编号分别调用 `chainscope_read_window`，以 `kind:"audio"` 试听两路，以 `levels` 或 `spectrum` 定量比较，结束后调 `chainscope_release`。这个流程可独立于 QQ Host 使用。停止播放后仍可能有保留的图表，判断音色应以实际收到的音频为准。

## 用 QQ Daddy 监听整条通道

按需申请目标监听点的一小段声音即可。读取已保存工程中的参数与试听当前播放是两个操作。无需逐轨导出 WAV。

将 QQ Daddy 监听服务添加到支持 **stdio MCP** 的本地 Agent 客户端。Windows 示例使用默认安装目录；支持自选路径的客户端把 `command` 换成实际 CLI 路径。

```json
{"mcpServers":{"qq-daddy-audio":{"command":"D:\\Program Files\\QQ Daddy\\QQ Daddy CLI.exe","args":["--live-audio","mcp"]}}}
```

1. 调 `list_audio_taps`，参数为 `{}`。按返回的 `host`、`name` 匹配轨道，取完整 `source`。命令行也可用 `& $qq --live-audio list`。空列表表示**当前未发现可用的 QQ Daddy 监听点**。
2. 在目标段落播放或演奏时调 `listen_audio`，例如 `{"source":"<上一步的完整 source>","seconds":2}`。每次接收接下来的 0.05–4 秒，可返回单声道或立体声。选中的一路按需取音，音频在内存中传递，无须逐轨导出 WAV。
3. 读取 MCP 返回的 `audio` 内容块；元数据含 `host_peak` 和 `encoding_gain`。只有电平、截图或工具列表时，不能据此描述音色。宿主没在输出、窗口超时或轨名重名时，核对播放状态与监听点后再取。
4. 插件面板的「谱面 MIDI」给 DAW 乐器轨送音符。Agent 想听处理后的音频时，直接取监听点，无须连接谱面。Cubase 有实时音频验证记录；接入其他宿主时，以实际能枚举监听点并收到该路音频为准。

## 拆分分轨

先用 `{"op":"stems.models"}` 看 `id`、`help_zh`、`stems`、`model_bytes` 和设备选项。选择用途时，`mdx5` 拆鼓五轨；`mdx6` 配 `layout:"native"` 分开 Ride 与 Crash；`sw6` 为全曲六轨；`kara_roformer` 用于卡拉 OK 留和声；`pure_inst` 用于提取纯伴奏。硬件可选 `auto`、`cpu` 或 `gpu`。可选权重缺失时先核对所需容量，按实际需要调 `stems.download`。

```json
{"op":"stems.split","source":"D:/Music/Drums.wav","model":"mdx6","layout":"native","device":"cpu","output_parent":"D:/Music/Stems"}
```

交付时引用 `result.output_dir` 和 `result.stems` 返回的实际路径。报告本轮检查的是保存文件、ARA 会话还是实时声音，以及真正回读到的结果。

## 在 Cubase 事件中验收 QQ Daddy 谱面

用户要在卷帘里对照 PITCH 校订 MIDI 时，交付位置是指定音频事件的 QQ Daddy 扩展。在任意位置多建一条 MIDI 轨，或仅导出 MID，用户双击原事件时都看不到这次校订。

1. 离线工作前记录来源工程、目标轨、音频事件在工程中的起点、源偏移和时长，并另存副本。要使用整轨扩展时，还需核实目标轨已启用 QQ Daddy。事件绑定和整轨启用是两项独立状态。
2. 已有工程使用宿主给这个事件的完整 `modification_id`。将它逐字与 QQ Daddy 容器 `qq-project-scores-1` 的 `regions[].modification` 对照。某次实际读回的来源是 `<UUID>`，修改对象是 `<UUID>.1`，其他事件的后缀可能不同。不能凭轨名、WAV 名或自己拼的后缀选择事件。只掌握来源 ID 时，把绑定记为待核实。保留 PITCH、原始识别和其他事件，修改时核对原谱面修订号。
3. 已有谱面先读当前版本。独立原生核对工程可用 `score.export` 生成。已有 CPR 的任意事件绑定，不能假定这个导出操作会就地替换。保存并重开交付副本后，从同一目标事件验收，不要重新识别覆盖编辑稿。

```powershell
& $qq --prism-live panels
& $qq --prism-live sessions
& $qq --prism-live snapshot $sessionId --base $revision
& $qq --prism-live pitch $sessionId --base $revision --axis project --start $start --end $end --low $low --high $high
```

先从活动会话取得会话 ID 和修订号。时间以工程秒为单位，音高使用 MIDI 音高编号，查询范围选实际有演奏的地方。比对该事件的音符数、音高、起止时间、力度，再检查同一修订同一位置的 PITCH 数据。报告分开写明离线文件回读、宿主重开后卷帘读回及屏幕叠加观察结果。仅通过文件校验时，写“已写入，宿主显示待验”。插件报告 `binding_mismatch` 时，对照返回的来源、修改对象与归档编号。

## 实时 MIDI 的连接、回执与登录

只在用户需要操作正在运行的 Cubase 或 Nuendo 时建立实时连接。在主程序的问号说明里打开“实时 MIDI 连接”，或向 `--project-api` 提交以下请求。离线读写工程、创建 MIDI、读取已保存的音源预置可直接执行。

| 要检查什么 | 单次 JSON 请求 |
| --- | --- |
| 看本机 MIDI 输入和输出 | `{"op":"instrument.live.ports"}` |
| 查看 Cubase 的端口及实际回执 | `{"op":"instrument.live.status","host":"Cubase"}` |
| 复用保存的端口并配置宿主脚本 | `{"op":"instrument.live.configure","host":"Cubase"}` |
| 指定一对已有专用总线 | `{"op":"instrument.live.configure","host":"Cubase","layout":"buses","a":"实际发送端口名","b":"实际返回端口名"}` |
| 查看 Windows 登录设置 | `{"op":"instrument.live.login"}` |
| 启用静默登录或恢复原设置 | `{"op":"instrument.live.login","enabled":true}` 或 `{"op":"instrument.live.login","enabled":false}` |

Windows 的 `loopmidi_running` 只表示后端进程。分别看 `tx_visible`、`rx_visible` 和 `host_ack`。回执来自运行中宿主对本次请求标识的响应。使用其他虚拟 MIDI 后端时以端口和宿主回执为准。macOS 可在“音频 MIDI 设置”中启用 IAC 并建立两个专用总线。首次配置脚本后，在对应宿主重新载入 MIDI Remote。选中乐器轨后再读 `instrument.live.parameters`，确认目标音源、参数名和当前值，再用 `instrument.live.set` 修改并回读。超时后先查询再决定是否重试。
