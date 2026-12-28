# 1.4.65 安装位置

Windows 的 LastInstallDir 与 StemResourcesDir 存在 HKLM 64 位 Software/Qing Audio/QQ Daddy。无独立资源记录时兼容原安装目录。两款安装器独立保存，资源校验成功后才登记。PreviousStemResourcesDir 保留旧位置的自选模型查找。资源 1.0.0 复用 8 份旧归档，需配套新版 Resources 安装器。命令行 stems.models 返回资源根目录和工作脚本是否可达。完整校验由安装程序按哈希执行。macOS 见 packaging/macos/HANDOFF.md。以下为历史规则。

## 1.4.63 分轨资源独立更新

本体版本沿用产品号，基础分轨资源另用 1.0.0。Lite 仍为单包。请始终保留每个版本自己的安装说明、用户说明和「请把这个喂给agent.zip」。分轨资源只用于已有授权的交付渠道。

- Windows 日常构建用 packaging/assemble-windows.ps1，省略 -BuildStemResources。packaging/stem_packages.py index 从经校验的 stems-windows-x64-1.0.0.json.gz 恢复清单，stem_include.py 为 windows.iss 生成校验与外部文件条目。无需引擎和权重。首次交付给 Windows 用户两个安装程序。先安装本体，再运行独立的 QQ Daddy Resources 安装程序，旁边保留 StemResources。普通更新只需本体。两者读取共享的上次安装目录，兼容原有 Inno 安装位置，允许手动修改。资源安装器自动读取完整 ZIP 或同名 .001 与 .002 两个分卷，并对照原始哈希验证。控制器扩展与音频转 MIDI 模型归本体。
- 仅当发布分轨变更时，在新的 staging 用 -BuildStemResources 和干净的 StemEngine、DrumModelDirectory、SongModels。保持用户目录隔离。更新资源号与固定清单，按组件 revision 复用未变的已有归档及其 SHA256。不要把历史版本的目录改作输出。管理器可执行 python packaging/stem_packages.py plan <stems.json> <安装目录> 读取待下载列表。缺少本地清单的旧版也按真实文件校验，绝不删除额外模型。
- Mac 最低为 macOS 13.3。Apple Silicon 与 Intel 共用 Universal 安装器。完整版首次安装需本体与 Resources 两个 ZIP，分别运行 Install QQ Daddy 和 Install QQ Daddy Resources。两个安装器可分盘，各自记住上次目录并允许改选。日常只更新本体，资源版本变化或损坏时再安装 Resources。Lite 使用自己的 Universal 单包。每种架构的 PKG 是内部材料，切勿直接分发。详见 [macOS 交接](packaging/macos/HANDOFF.md)。

# QQ Daddy 安装与升级约定

Windows 主程序默认路径为 `D:\Program Files\QQ Daddy`，安装界面可改。ARA 模块自动安装到 `%CommonProgramFiles%\VST3\QQ Daddy.vst3`。

用户要求从下一次安装 QQ Daddy 起，一并卸载旧版 ACE-DAW。单纯开发、构建、测试包或标为 Stable 均不触发当前电脑的卸载。

- Windows MSI 旧产品通过 Windows Installer 的 UpgradeCode `{4C9D61DD-4687-5641-A04D-EC1751B461E6}` 识别。1.4.11 ProductCode 为 `{7C2976CD-EBDD-5677-BF22-32919B1CA737}`。
- 本机日常使用的是 `D:\Program Files\ACE-DAW-Transfer` 下的便携安装。成功安装并回读新版后，移除可确认归属于旧程序的文件及旧程序入口。遇到同目录的未知文件、工程或用户资料时保留。迁移失败须报告，并允许重新执行。
- 用户工程、媒体、个人设置、原工作区、历史交付与冻结的备份均保留。Prism、ACE Studio、Cubase 和 Nuendo 属于独立产品。
- QQ Daddy 在本机分析 WAV，负责音符识别、导听和工程内对拍。安装并授权原厂 Prism 后，可在「音频转MIDI」页为同一段录音生成原厂参照。A/B 范例附有两份可直接导入 DAW 的 MIDI。

## macOS 排版与字体

构建前在工程根目录运行 `python3 packaging/check_ui_text.py`，检查转换器、谱面编辑器及手册的 UTF-8 文本。Mac 构建机使用本次打包的 Python/Tk 和应用依赖，在图形桌面运行 `python3 packaging/check_ui_text.py --window`。检查会切换中英文，在最小和常用窗口尺寸测量文字控件、检查重叠，并用 Core Text 检查系统字体和界面实际使用的字体能否绘出中英文、音名和标点。

最终使用安装包在 Mac 上核对以下画面，记录系统版本、界面语言、实际显示器缩放和截图。

- 安装向导与转换器。核对简体中文和 English、首次说明、右上角问号、XML 格式说明、复选框和底部按钮。缩到最小再放大，确认长句能换行，底部控件可滚动到达。用含中文、空格和括号的测试工程名核对文件选择与路径显示，例如 `配乐 · 第03幕（修订）.acep`。
- 谱面与 ARA。在独立谱面窗口和 Mac 上的 Cubase 或 Nuendo 中打开测试谱面，检查导听、对照和恢复按钮、钢琴键名与时间尺。切换中英文及 Dark / Light，拖动窗口并关闭重开，检查文字、图标和点击区域随布局对齐。
- 显示缩放。分别在普通 1× 和 Retina 2× 显示模式核对截字、控件遮挡、异常字符和缺字方框。如当次设备只覆盖一种模式，在验证记录中写明另一种待测。Tk 的 `tk_scaling` 数值和实际显示器的 Retina 倍率分别记录。

## Windows 统一安装包

在 D 盘准备 QQ_DADDY_AUDIO_RUNTIME、两款鼓模型、packaging/song-models.json 列出的歌曲模型、独立 PyTorch 分轨运行环境和洁净的 ARA 成品。用 packaging/QQ-AI-Daddy.spec 冻结桌面程序与 CLI。packaging/build-ara.ps1 分别暂存 QQ Daddy ARA、谱面编辑器和可选的原厂参照读取程序。packaging/prepare_ab_examples.py 从已绑定的原版结果与同一 WAV 生成双份 MIDI 和谱面。packaging/assemble-windows.ps1 接收冻结目录、原生插件和谱面程序目录、Inno Setup 编译器、鼓模型、歌曲模型、分轨引擎、A/B 范例，以及 Reference Tools 中的 QQ Prism Reference.exe。安装时运行 --check-runtime 核对本地组件。整套程序可断网使用。

完整安装包有一个 Setup.exe 和相邻的数据分卷。用户运行 Setup.exe 即可，分卷保持在同一目录。主程序、分轨引擎和模型随用户选择的安装目录，ARA 自动安装到系统 VST3 目录。

Windows 歌曲分轨使用 CPython 3.10.11 x64 和 audio-separator 0.48.0。本机安装包包含 torch 2.5.1+cu121、torchaudio 2.5.1+cu121 和 torchvision 0.20.1+cu121。从 Python 官方嵌入式发行获取解释器，使用同位数、同 ABI 的 PyTorch 官方 wheel。python310._pth 包含标准库 zip、运行目录、Lib/site-packages 和 import site。分轨子进程按本地模型配置离线初始化，浮点 WAV 写完并校验后才发布结果目录。来源与本地使用说明见随包手册。
