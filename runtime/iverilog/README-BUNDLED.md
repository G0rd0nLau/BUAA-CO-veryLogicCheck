# 内置 Icarus Verilog 运行时

本目录包含用于本地语法检查的 Icarus Verilog Windows x64 运行时，已经裁剪为编译检查所需的最小文件集合。

## 版本与来源

- 版本：Icarus Verilog 12.0 (devel) `s20150603-1539-g2693dd32b`
- 平台：Windows x64，MinGW 构建
- 原始安装包：<https://bleyer.org/icarus/>（`iverilog-v12-20220611-x64_setup.exe`）
- 上游源码：<https://github.com/steveicarus/iverilog>
- 许可证：GNU General Public License v2（见同目录 `COPYING`）

## 保留的文件

- `bin/iverilog.exe`：编译驱动
- `bin/vvp.exe`：仿真器（本工具默认不调用，保留以便后续扩展）
- `lib/ivl/ivl.exe`、`ivlpp.exe`、`null.tgt`、`vvp.tgt` 等编译目标
- 运行所需的 MinGW DLL 和系统 VPI 模块

没有修改任何二进制文件；`COPYING` 为 GPLv2 原文。

## 路径含空格时的处理

Icarus 12 的 Windows 版在安装路径包含空格时，内部调用 `ivlpp`/`ivl` 可能失败。检查器检测到项目路径含空格时，会把本目录复制到：

```text
%LOCALAPPDATA%\veryLogicCheck\runtime\iverilog-12.0-20220611
```

然后使用缓存副本编译。缓存只复制一次，后续直接复用；删除该目录即可强制重新复制。

## 为什么不用网页评测器

原项目是一个完整的本地网页评测器，包含题库、测试数据、服务端和前端。本项目只保留最核心的“编译 + 语法诊断”能力，避免 Node.js、浏览器服务和大量测试数据，保持轻量、离线、开箱可用。
