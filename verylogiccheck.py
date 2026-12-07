#!/usr/bin/env python3
"""命令行入口：检查指定目录下的 Verilog 源文件。"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from verylogiccheck import __version__
from verylogiccheck.core import (
    APP_NAME,
    DEFAULT_STD,
    STD_CHOICES,
    CheckerError,
    compile_files,
    detect_modules,
    discover_sources,
    format_report,
    guess_top_module,
    result_to_json,
)


def _configure_console() -> None:
    """尽量让 Windows 控制台正确显示中文。"""

    if os.name == "nt":
        try:
            import ctypes

            ctypes.windll.kernel32.SetConsoleOutputCP(65001)
            ctypes.windll.kernel32.SetConsoleCP(65001)
        except Exception:
            pass
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _supports_color() -> bool:
    if os.environ.get("NO_COLOR"):
        return False
    return bool(getattr(sys.stdout, "isatty", lambda: False)())


class _Colors:
    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def wrap(self, text: str, code: str) -> str:
        if not self.enabled:
            return text
        return f"\033[{code}m{text}\033[0m"

    def green(self, text: str) -> str:
        return self.wrap(text, "32")

    def red(self, text: str) -> str:
        return self.wrap(text, "31")

    def yellow(self, text: str) -> str:
        return self.wrap(text, "33")

    def cyan(self, text: str) -> str:
        return self.wrap(text, "36")

    def bold(self, text: str) -> str:
        return self.wrap(text, "1")


def _print_report(result, *, show_raw: bool, no_hints: bool) -> None:
    color = _Colors(_supports_color())
    print(color.bold(f"{APP_NAME}  v{__version__}"))
    print(f"目录   : {result.root}")
    compiler = result.compiler or "未找到"
    suffix = "（内置运行时）" if result.bundled else ""
    print(f"编译器 : {compiler}{suffix}")
    print(f"文件   : {len(result.files)} 个")

    if result.environment_error:
        print()
        print(color.red("环境错误：") + result.environment_error)
        return

    if not result.diagnostics:
        print()
        print(color.green(f"✓ {result.status_text}：没有发现语法错误。") + f"（{result.elapsed:.2f}s）")
        return

    print()
    for diagnostic in result.diagnostics:
        level = {"error": "错误", "warning": "警告", "info": "信息"}.get(diagnostic.severity, diagnostic.severity)
        tag = color.red(f"[{level}]") if diagnostic.severity == "error" else color.yellow(f"[{level}]")
        location = diagnostic.display_location(result.root)
        print(f"{tag} {color.cyan(location)}  {diagnostic.message}")
        if diagnostic.context:
            print(f"       {color.bold('>')} {diagnostic.context}")
        if diagnostic.hint and not no_hints:
            print(f"       {color.green('提示')}：{diagnostic.hint}")

    print()
    summary = f"{result.status_text} — {len(result.errors)} 个错误，{len(result.warnings)} 个警告"
    summary += f"，耗时 {result.elapsed:.2f}s"
    print(color.red(summary) if not result.ok else color.green(summary))

    if show_raw and result.output.strip():
        print()
        print("----- 原始编译输出 -----")
        print(result.output.rstrip())


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="verylogiccheck",
        description="veryLogicCheck — 离线检查 Verilog 文件的语法错误（内置 Icarus Verilog）。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例：\n"
            "  python verylogiccheck.py                     检查当前目录\n"
            "  python verylogiccheck.py D:\\co\\p5           检查指定目录\n"
            "  python verylogiccheck.py --recursive --top mips\n"
            "  python verylogiccheck.py --json-out report.json\n"
            "  python verylogiccheck.py --gui               打开图形界面\n"
        ),
    )
    parser.add_argument("path", nargs="?", default=".", help="要检查的目录或单个 .v 文件（默认：当前目录）")
    parser.add_argument("--recursive", "-r", action="store_true", help="递归检查子目录")
    parser.add_argument("--ignore-testbench", action="store_true", help="忽略 tb_*.v、*_tb.v 等 testbench 文件")
    parser.add_argument("--top", help="指定顶层模块名（默认自动识别；也可留空让 Icarus 自行判断）")
    parser.add_argument(
        "--std",
        default=DEFAULT_STD,
        choices=STD_CHOICES,
        help=f"Verilog 标准（默认 {DEFAULT_STD}；SystemVerilog 可用 2012）",
    )
    parser.add_argument("--define", "-D", dest="defines", action="append", default=[], metavar="NAME[=VALUE]", help="定义宏")
    parser.add_argument("--include", "-I", dest="includes", action="append", default=[], metavar="DIR", help="额外 include 目录")
    parser.add_argument("--timeout", type=float, default=60.0, help="编译超时秒数（默认 60）")
    parser.add_argument("--compiler", help="指定 iverilog 可执行文件，默认使用内置运行时")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出完整结果")
    parser.add_argument("--json-out", metavar="FILE", help="把 JSON 结果写入指定文件（UTF-8，自动启用 JSON 模式）")
    parser.add_argument("--list", action="store_true", help="只列出将要参与编译的文件")
    parser.add_argument("--raw", action="store_true", help="在文本报告中附带原始编译输出")
    parser.add_argument("--no-hints", action="store_true", help="不显示中文修复提示")
    parser.add_argument("--strict", action="store_true", help="把警告也视为失败")
    parser.add_argument("--gui", action="store_true", help="启动图形界面")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_console()
    args = build_parser().parse_args(argv)

    if args.gui:
        from verylogiccheck.gui import run

        return run(args.path if args.path != "." else None)

    root = Path(args.path).expanduser()
    if not root.exists():
        print(f"路径不存在：{root}", file=sys.stderr)
        return 2

    try:
        if args.list:
            files = discover_sources(root, args.recursive, args.ignore_testbench)
            modules = detect_modules(files)
            if not files:
                print("没有找到 .v / .sv 文件。")
                return 1
            print(f"共 {len(files)} 个文件：")
            for path in files:
                names = ", ".join(modules.get(path, [])) or "-"
                if root.is_file():
                    shown = path.name
                else:
                    try:
                        shown = path.relative_to(root.resolve())
                    except ValueError:
                        shown = path
                print(f"  {shown}    [module: {names}]")
            top = guess_top_module(files)
            if top:
                print(f"自动识别的顶层模块：{top}")
            return 0

        result = compile_files(
            root,
            recursive=args.recursive,
            ignore_testbench=args.ignore_testbench,
            top=args.top,
            std=args.std,
            defines=args.defines,
            include_dirs=args.includes,
            timeout=args.timeout,
            compiler=args.compiler,
        )
    except CheckerError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2

    if args.json or args.json_out:
        payload = result_to_json(result)
        if args.json_out:
            try:
                Path(args.json_out).write_text(payload + "\n", encoding="utf-8")
            except OSError as exc:
                print(f"无法写入 JSON 文件：{exc}", file=sys.stderr)
                return 2
        else:
            print(payload)
        if result.environment_error:
            return 2
        if not result.ok or (args.strict and result.warnings):
            return 1
        return 0

    _print_report(result, show_raw=args.raw, no_hints=args.no_hints)
    if result.environment_error:
        return 2
    if not result.ok:
        return 1
    if args.strict and result.warnings:
        print("严格模式：存在警告，返回失败。")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
