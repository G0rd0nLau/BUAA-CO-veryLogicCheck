<div align="center">

# veryLogicCheck

<img src="assets/icon.png" alt="icon" width="256" height="256">

**轻量、离线、免联网的 Windows Verilog 语法检查器**

面向北航《计算机组成原理》上机（P3–P7，尤其是 P5/P6 的 Verilog CPU）进行设计，
把 `iverilog` 的编译错误整理成「文件 + 行号 + 中文修复提示」，实测新北地下机房可用。

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11-lightgrey.svg)](#)
[![Python](https://img.shields.io/badge/Python-3.9%2B-blue.svg)](#)
[![Icarus Verilog](https://img.shields.io/badge/built%20with-Icarus%20Verilog%2012.0-green.svg)](#)
[![Release](https://img.shields.io/badge/release-v1.0.0-brightgreen.svg)](../../releases)

</div>

## 为什么选择它

Xlinx ISE的本地语法检测不全面常导致上传测评CE浪费大量时间？试试veri-logicCheck吧！

| | veryLogicCheck | 评测端评测器 |
|---|---|---|
| 离线可用 | ✅ 完全离线，不联网 | ❌ 需要连接服务端 |
| 安装体积 | ~16 MB 单个安装包，可与设计文档一同上传到10空间 | 数百测试数据 |
| 依赖 | 零依赖（自带 Python / iverilog） | 配置运行环境 |
| 速度 | 双击即用，单文件检查 < 1 s | 土豆测评机排队 |
| 定位 | **上机前快速查语法** | 完整逐点评测 |

![](assets/example.png)

## 特点

- **完全离线**：内置 Icarus Verilog 12.0（Windows x64），无需安装 iverilog、无需联网。
- **零配置**：双击启动，自动扫描当前目录；路径含中文、空格都能用。
- **中文诊断**：把英文报错整理成「文件:行号 + 说明 + 修复建议 + 源码行」。
- **双形态**：安装包 / 便携版 exe 免装 Python；源码版适合二次开发和批量脚本。
- **多文件工程**：自动识别顶层模块，支持 `` `include ``、宏定义、Verilog-2005 / SystemVerilog-2012。

## 下载安装

### 方式一：安装包（推荐）

从 [Releases](../../releases) 下载 `veryLogicCheck-Setup-1.0.0.exe`（约 16 MB）：

1. 双击安装包，按向导完成安装（默认装到 `%LOCALAPPDATA%\Programs\veryLogicCheck`，**不需要管理员权限**）。
2. 从桌面或开始菜单启动 **veryLogicCheck**。
3. 选择你的 Verilog 作业目录，点击 **检查全部**（或按 `F5`）。

卸载：Windows「设置 → 应用」中搜索 veryLogicCheck，或开始菜单里的「卸载 veryLogicCheck」。

> 安装包未做代码签名，SmartScreen 可能提示「未知发布者」，点击「更多信息 → 仍要运行」即可。
> 安装包不会关联 `.v` 文件类型，不影响你现有的编辑器。

### 方式二：便携版 exe

下载 `veryLogicCheck.exe`（约 17 MB），双击即用，免安装、免 Python。
首次启动会解压到系统临时目录，约 1–2 秒；全程不访问网络。

### 方式三：源码版

需要 Windows 10/11 + [Python 3.9+](https://www.python.org/downloads/)（安装时勾选 **Add Python to PATH**）。

```powershell
git clone https://github.com/<your-name>/veryLogicCheck.git
cd veryLogicCheck
python verylogiccheck.py            # 命令行
.\veryLogicCheck.cmd                # 图形界面
```

## 图形界面

| 区域 | 作用 |
|---|---|
| 源文件 | 扫描到的 `.v` / `.sv` 文件、模块名、检查状态、错误/警告数 |
| 问题列表 | 按「错误 → 警告」排序；双击跳转到源文件对应行 |
| 编译输出 | Icarus 原始输出，便于排查复杂问题 |
| 文本报告 | 可直接复制或另存为 `.txt` 的完整报告 |
| 标准 | 默认 Verilog-2005；用了 `logic`、`always_ff` 请切到 2012 |
| 顶层模块 | 留空自动判断；多顶层时可手动填写 |

快捷键：`F5` 检查全部，`Ctrl+O` 选择目录。
双击问题行会优先用 VS Code 打开并定位到行，其次 Notepad++，最后系统默认程序。

## 命令行

```powershell
python verylogiccheck.py                 # 检查当前目录
python verylogiccheck.py D:\co\p5        # 检查指定目录/文件
python verylogiccheck.py . --top mips    # 多文件工程，指定顶层
python verylogiccheck.py . -r --ignore-testbench
python verylogiccheck.py . --std 2012    # SystemVerilog-2012
python verylogiccheck.py . --json-out report.json   # JSON 报告（UTF-8）
python verylogiccheck.py . --strict      # 警告也视为失败
```

也可以双击 `veryLogicCheck-cli.cmd`：不带参数检查当前目录，把文件夹拖到它上面检查该文件夹。

<details>
<summary><b>完整选项</b></summary>

```text
--recursive, -r       递归检查子目录
--ignore-testbench    忽略 testbench（tb_*.v、*_tb.v、testbench*.v）
--top NAME            指定顶层模块
--std {1995,2001,2005,2005-sv,2009,2012}
--define, -D NAME[=VALUE]
--include, -I DIR
--timeout SECONDS     编译超时（默认 60）
--compiler PATH       指定外部 iverilog（一般不需要）
--json                JSON 输出到终端
--json-out FILE       JSON 输出到文件
--list                只列出参与编译的文件和模块
--raw                 文本报告附带原始编译输出
--no-hints            关闭中文修复提示
--strict              把警告视为失败
--gui                 启动图形界面
```

</details>

## 工作原理

对每个工程执行类似下面的命令：

```text
iverilog -B <内置运行时>/lib/ivl -g2005 -t null -I <工程目录> <所有 .v/.sv 文件>
```

- `-t null` 完成**预处理、语法分析和模块展开**，但不生成仿真文件——快、不落盘。
- 返回码 0 且无 `error` 级诊断即通过；只有 `warning` 也算通过（但会显示）。
- 因此能发现：语法错误、`begin-end` 不匹配、端口数量/名称错误、未知模块、重复声明、`` `include `` 缺失、宏未定义等。

> ⚠️ 这是**语法 / 静态连接检查**，不是功能评测。上机前仍建议用课程 testbench 做仿真。

## 常见问题

**提示「没有找到 .v / .sv 文件」** — 默认只扫描当前目录不递归；确认扩展名是 `.v`/`.sv`，子目录请勾选「包含子目录」或加 `-r`。

**报 `Unknown module type: xxx`** — 通常不是语法问题：实现该模块的文件没一起编译，或多个工程混在同一目录。把相关文件放同目录，或勾选「包含子目录」。

**Vivado / 课程环境能过，这里报错** — ① 课程可能默认 SystemVerilog，切「标准」到 2012；② 厂商原语（`IBUF`、`BUFG`）Icarus 没有；③ 检查 `` `include `` 路径。

**路径含中文 / 空格** — 自动处理：编译器路径含空格时，运行时会复制到 `%LOCALAPPDATA%\veryLogicCheck\runtime\`（只复制一次）。缓存损坏就删掉该目录重跑。

**命令行中文乱码** — 启动器已自动 `chcp 65001`；手动运行先执行 `chcp 65001`。

**杀毒软件误报** — 内置的是 Icarus 官方 Windows 构建的未修改二进制（来源见 [`runtime/iverilog/README-BUNDLED.md`](runtime/iverilog/README-BUNDLED.md)）。PyInstaller 单文件打包可能触发部分杀软的启发式规则，可改用源码版。

## 项目结构

```text
├─ release/veryLogicCheck-Setup-1.0.0.exe   # 最终安装包
├─ dist/veryLogicCheck.exe                  # 免 Python 便携版
├─ verylogiccheck/
│  ├─ core.py                               # 扫描、编译、诊断解析
│  └─ gui.py                                # Tkinter 图形界面
├─ verylogiccheck.py                        # 命令行入口
├─ launcher.py / verylogiccheck.spec        # PyInstaller 打包
├─ installer/setup.iss                      # Inno Setup 安装脚本
├─ assets/icon.png                          # 所有图标的源文件
├─ runtime/iverilog/                        # 内置 Icarus Verilog 12.0（GPLv2）
├─ examples/{ok,error,multi}/               # 示例工程
└─ tests/test_core.py                       # 单元测试（18 个）
```

## 开发与测试

```powershell
python -m unittest discover -s tests -v    # 运行测试（含真实编译示例）

python tools\make_ico.py                   # 换图标：替换 assets/icon.png 后重新生成 ico

pyinstaller --noconfirm --clean verylogiccheck.spec   # 重新打包便携版
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" installer\setup.iss   # 重新编译安装包
```

依赖：Python 标准库（运行时）；打包需要 [PyInstaller](https://pyinstaller.org)、[Inno Setup 6](https://jrsoftware.org/iscinfo.php)、[Pillow](https://python-pillow.org)（仅生成 ico）。

本项目与北京航空航天大学、课程组及原评测器作者无隶属关系。

## 致谢

- 灵感来自 [cqy20070511/BUAA-CO_P3-P7-local_judge](https://github.com/cqy20070511/BUAA-CO_P3-P7-local_judge) 的本地评测思路。
- [Icarus Verilog](https://github.com/steveicarus/iverilog) — 编译核心。

## 许可证

- 本项目原创代码与文档：[MIT](LICENSE)
- `runtime/iverilog/` 下的 Icarus Verilog：GPLv2，见 [`runtime/iverilog/COPYING`](runtime/iverilog/COPYING)
