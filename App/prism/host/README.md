# Windows 单片段 Prism ARA 归档宿主

`prism-archive-host.exe` 在自己的进程内加载已安装且允许无交互分析的 Prism 1.0.1。宿主为 WAV 建立 ARA 音源、修改对象和播放区域，通过 VST3 的隐藏父窗口挂接编辑器，泵送 Windows 消息，提供模拟播放时钟和音频回调。整个调用从命令行完成。

```powershell
& .\prism-archive-host.exe 'D:\Audio\take.wav' 'D:\Codex\Temp\Prism-Take-01' --source-start 2.5 --duration 4 --playback-start 12
```

输入支持单声道或双声道 RIFF/WAVE 的 PCM16、PCM24、PCM32 和 float32，源采样率取自文件。宿主在内存中解码整份音源，适合导出的短片段。输出目录须为新目录，父目录须已存在。三个位置参数都是秒。上述例子将源的 `[2.5, 6.5)` 对应到工程的 `[12, 16)`。省略时使用整份音源，工程位置从零开始。新建宿主的音乐上下文为 120 BPM、4/4。可用 `--plugin` 指定 Prism 1.0.1 bundle 的绝对路径。

默认最多等待 120 秒。可用 `--wait` 调整。成功退出码为 0。宿主等到播放区域可读、模型已报告完成或已发送内容变更，并在随后 200 毫秒内持续可读。超时会保存当下数据，在 `host.json` 标记 `timeout` 并返回 2。输入、装载或写入失败返回 1。`--no-view` 用于复现实验中的对照条件。

| 输出文件 | 内容和时间基准 |
|---|---|
| `document.ara` | 由 Prism 的 ARA 文档保存接口生成的完整原始归档，供上层 PITCH 读取器使用 |
| `ara-notes.tsv` | ARA 原始音符行，保留下发的 Hz、MIDI 音高、归一化音量、开始、起音、音符与信号时长。此次播放区域实际给出源时间秒，边界重叠音符可越过裁剪范围 |
| `content-availability.tsv` | 对 source、modification 和 playback_region 实测的可用性，对应 Notes 10、Tempo 20、BarSignatures 21、StaticTuning 31、KeySignatures 42、SheetChords 45 |
| `component.state` | VST3 组件 `getState` 的原始输出，包含 UI 及 Bypass 信息 |
| `host.json` | 插件身份、音源、播放区域位置、完成标志、回调计数、VST3 参数、ARA 算法枚举及各状态读取返回码 |

在 Prism 1.0.1、48 kHz 实测中，`isAudioSourceContentAnalysisIncomplete` 在归档和播放区域已经可读时仍为真。ARA 规范给播放区域的事件定义了播放时间。Prism 对平移和裁剪区域实际返回源秒，TSV 保留了这些原始值。将时间交给工程时，用 `playback_start_s + source_time_s - source_start_s` 并按区域范围裁剪。

## 重建

本机验证了 CMake、Visual Studio 2022 x64、ARA SDK 2.3.0.001 和 VST3 SDK 3.7.11 的 Release 构建。从已有 SDK 源码构建的命令如下。

```powershell
$src = 'D:\Projects\Prism-Pitch-Access\host'
$build = 'D:\Codex\Temp\Prism-Pitch-Access-rebuild'
$ara = 'D:\Codex\Temp\QQDeBreath-ARA-VST3-AU-git-1.19\external\ARA_SDK'
$vst = 'D:\Codex\Temp\Cubase-Prism-Access-20261129-cd276bb4\vst3-3.7.11'
$cm = 'C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe'
& $cm -S $src -B $build -G 'Visual Studio 17 2022' -A x64 "-DARA_SDK_DIR=$ara" "-DVST3_SDK_DIR=$vst"
& $cm --build $build --config Release --target prism-archive-host --parallel 4
```

生成的 `Release\prism-archive-host.exe` 动态使用 Windows 系统库、Microsoft Visual C++ x64 运行时，以及本机 Prism 安装包中的插件和 ONNX Runtime。

## 随附的 SDK 许可原文

ARA API 和 ARA Host Library 标注版权为 Celemony Software GmbH，ARA Library 亦注明与 PreSonus Software Ltd. 合作开发。链接使用的版本附带 Apache License 2.0。VST3 SDK 3.7.11 属于 Steinberg Media Technologies GmbH，其根目录与 pluginterfaces 的许可文件列出 Steinberg VST3 License 和 GPLv3 两种选择，base、public.sdk 及部分宿主示例文件的许可文本列出三条再分发条件。构建使用实际源码文件附带的许可。三个本机 SDK 原文保存在同目录 `licenses` 下。
