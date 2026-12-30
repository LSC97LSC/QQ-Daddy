# 给 Agent · QQ Daddy 1.5.54 Logic 复测

用户只需把这个 ZIP 交给你。请你解压、执行、核对并交回一份结果。默认用合成数据，不需要作品、授权 DAW、打开 Logic 或配置 MCP。不要覆盖本机的软件、修改工程或上传文件。

如果用户提供了原工程与旧报告，希望对比新旧识别结果，请直接看第 19 篇第 1.1 节，使用 --logic 和 --previous，跳过合成自测。

## 默认任务 · 旧版电脑也可以做

1. 将 ZIP 完整解压到新目录。确认 `logic_recheck.py` 与 `QQ Daddy Logic.pyz` 在同一目录。从这个目录运行下方命令。使用 Python 3.10 及以上，不用安装第三方库。Windows 可把 `python3` 换为 `py -3`。不要改脚本或把读取器换成本机旧 CLI。
2. 任选一个此前没有使用过的结果文件夹，放在所有作品目录之外。例子给出相对路径，当前目录需可写。

~~~sh
python3 -I -S -B logic_recheck.py --demo --out "./Logic-Result"
~~~

3. 在输出目录中打开 `只回传这个-Logic-合成自测-1.5.54.zip`。核对 `report.json`。成功时应有以下结果。

| 字段 | 预期 |
|---|---|
| version、reader、demo_passed | 1.5.54、bundled_pyz、true |
| counts | 305 轨、367 个 MIDI 区域、8,006 个音符、15,622 个 CC、2 个程序切换、100 个音频区域 |
| portable_logic_controls | readback 为 true，有 2 条独立控制轨，CC11 和弯音各 1 点 |
| source_unchanged | true |
| npr_cc11_roundtrip | 默认 null，代表未调用桌面 CLI |

样例特意带有 5 条只能定位边界的记录，因此会同时看到 parse_status 为 partial。请勿将这些数字套在真实作品上。

4. 把输出目录里这一个 ZIP 交回本机用户。它只含 `report.json` 与 `结果.md`。即使 demo_passed 为 false，也保留这份报告并说明失败项。若未生成 ZIP，记录 Python 版本、出错阶段和去掉本地路径后的错误类别。不要回传音频、工程、截图、原始日志或个人路径。

## 选做 · 本机已经有 1.5.54 桌面程序

若另有同版 QQ Daddy CLI，且用户想核对完整往返，可在第一步直接改用下面的命令。将占位符换成实际可执行文件的绝对路径。没有同版 CLI 就只跑默认任务。

~~~sh
python3 -I -S -B logic_recheck.py --demo --out "./Logic-CLI-Result" --cli "/同版程序内的实际路径/QQ Daddy CLI"
~~~

此模式会再用独立样例执行 NPR → Logic → NPR。应看到 cli_version 为 1.5.54、npr_cc11_roundtrip 为 true，另有 cpr_file_check 和 npr_file_check 为 true。检查的是文件内事件，不能据此断言宿主已重开、试听或恢复插件。

## 选做 · 用户明确指定真实工程时

按第 19 篇第一节的 `--logic` 命令，只读指定的已保存 .logicx 包，另选工程外的空目录。不要扫描用户的其他工程。只交付该次新生成的脱敏结果 ZIP。
