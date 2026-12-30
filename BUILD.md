# QQ Daddy 1.5.54 · 构建与复核 / Build and verification

### 1.5.54 · 迁徙回归与 Mac 构建 / Transfer tests and Mac builds

- 从同版下载页取完整版与 Lite 的 Agent ZIP。按原文件内容分别存成 `packaging/agent-kits/full/请把这个喂给agent.zip` 和 `packaging/agent-kits/lite/请把这个喂给agent.zip`。在已配置依赖的环境使用下方命令。参数指向打包后的 CLI。
- Use the matching Full and Lite Agent ZIPs at the paths above. For each edition, run the following with its packaged CLI. The test generates its own synthetic audio and checks CPR and NPR offsets, source preservation and detection of a changed copy.

```text
python -B packaging/check_logic_rate.py --cli "path/to/QQ Daddy CLI"
```

- [macOS program release](.github/workflows/macos-program-release.yml) 只用于本仓库发布分支和临时构建机。维护者先将两版指南放入同版本草稿，核实两个旧版运行库和指南的 SHA-256 后构建，分别验证原生 Apple 芯片和 Rosetta 下的 x86_64 组件。无需下载分轨模型。真实 DAW 首扫及重开需要另外实测。
- The macOS release job builds new native targets on a disposable Mac and reuses verified runtimes. It requires a matching release draft with both guides. Intel execution under Rosetta does not establish native Intel hardware compatibility.

Windows x64 使用本机已验收的输出。macOS 用独立的 arm64 和 x86_64 组件组成通用安装程序。Mac 用已发布的 1.5.44 主程序包提供基础运行库，重新编译本版插件和编辑器。源码中的平台构建入口供开发者使用。公开仓库排除了私有传输脚本、个人环境、私有缓存和未确认分发许可的分轨权重。取得相应 SDK、授权与素材后再组装。未验证从全新环境复刻完整安装包。

Windows x64 releases use locally verified outputs. macOS installers contain arm64 and x86_64 components. Mac builds reuse the verified 1.5.44 runtime and compile the current plug-ins and score editor. Supply SDKs and licensed inputs locally. Private transfer jobs, machine settings and unconfirmed separation weights are excluded. A from-scratch reproduction of the full distribution has not been verified.

## Python · Desktop and CLI

从仓库根目录工作，使用独立的 Python 3.10 环境。应用入口为 App/qq_ai_daddy.py 和 App/qq_daddy_lite.py。以下仅检查基本导入、命令行及版本。音频和工程功能依赖本机运行库。  
Run from the repository root with a Python 3.10 environment. The following commands cover basic entry points only.

```sh
python -B App/qq_ai_daddy.py --help
python -B App/qq_daddy_lite.py --help
python -B App/qq_ai_daddy.py --check-runtime
```

查看 [Windows 打包定义](packaging/QQ-AI-Daddy.spec) 中的扩展模块、动态库和数据，以及 [Mac 运行库清单](packaging/macos/ventura-wheels.json)。准备 Tk、tkinterdnd2、NumPy、SciPy、ONNX Runtime、soxr、zstandard、python-rtmidi 及工作流需用的其余依赖。仅在完整分轨环境中使用兼容的模型与推理运行库。  
Consult the Windows spec and Mac wheel list for module and data requirements. Match CPU architecture and extension ABIs. The separation worker needs its own compatible runtime.

## Windows x64

Visual Studio 2022 C++ 工具、CMake 3.25 以上、JUCE 8、ARA SDK、Steinberg VST3 SDK、PyInstaller 和 Inno Setup。选择工具链后将相应 SDK 目录设为下列环境变量。  
Use the x64 developer shell with compatible SDK checkouts. The release host uses VST3 SDK commit 3cdf9ca5d1f5b1b21e0a86832aa4abe55607bd96.

```powershell
cmake -S App/prism/bridge/plugin -B build/native -A x64 "-DJUCE_PATH=$env:JUCE_PATH" "-DARA_SDK_PATH=$env:ARA_SDK_PATH"
cmake --build build/native --config Release --target QQAIDaddy_VST3 QQScoreEditor
cmake -S App/instrument_host -B build/host -A x64 "-DVST3_SDK_DIR=$env:VST3_SDK_DIR"
cmake --build build/host --config Release
```

设置 QQ_DADDY_AUDIO_RUNTIME、QQ_DADDY_MIDI_RUNTIME、QQ_DADDY_INSTRUMENT_HOST，另备同目录的 Display 和 Mixdown Guard 组件。按 [build-ara.ps1](packaging/build-ara.ps1) 核对其他原生组件和依赖。完整版与 Lite 分开设置输出目录。  
Set the three paths above and supply the sibling native tools or overrides named in the spec. The spec also needs its packaging helpers on PYTHONPATH.

```powershell
$env:PYTHONPATH = (Resolve-Path ./packaging).Path
python -m PyInstaller --workpath build/work-full --distpath build/dist-full packaging/QQ-AI-Daddy.spec
python -m PyInstaller --workpath build/work-lite --distpath build/dist-lite packaging/QQ-AI-Daddy.spec -- --lite
```

装配入口为 [assemble-windows.ps1](packaging/assemble-windows.ps1) 和 [assemble-lite.py](packaging/assemble-lite.py)。按版别准备安装器、已获授权的示例和原生输出。制作 Agent 资料时，将同标签、同版别的 Agent ZIP 原样放到 packaging/agent-kits/full 或 packaging/agent-kits/lite 下，文件名用“请把这个喂给agent.zip”。  
Use the matching asset or its source kit at the indicated path before generating manuals and Agent deliverables. Keep the two editions separate.

## macOS

使用 Xcode、CMake、[原生组件清单](packaging/macos/native-inputs.json) 中的 JUCE 与 ARA SDK 版本。deps 下为 JUCE、ARA_SDK，按清单准备 ARA_API 和 ARA_Library。选择一个新的空输出目录。  
Use Xcode, CMake and pinned dependencies in deps. The manual workflow demonstrates native target builds. Universal application packaging additionally requires matching payloads. The public cache validator accepts local components only.

```sh
bash packaging/macos/native-build.sh build/mac-native "$PWD/deps"
```

[Instrument host](packaging/macos/build-instrument-host.sh) · [Component assembly](packaging/macos/personal-components.py) · [Universal packaging](packaging/macos/universal_build.py) · [Validation](packaging/macos/universal_accept.py)

安装器的 Ventura 13.3 目标与单项原生目标不同。逐架构检查实际最低系统、动态库、签名、宿主扫描与重新打开。只有文件读回或 Rosetta 结果时，不推断原生 Intel、宿主播放或插件恢复通过。  
Check minimum OS versions, dependency paths, signatures and loading separately for each architecture. Record native DAW tests independently from Rosetta and file-level checks.
