"""veryLogicCheck。

一个离线、零第三方依赖的本地 Verilog 语法检查工具：
- 自动发现同目录（或指定目录）下的 .v / .sv 源文件；
- 使用随项目内置的 Icarus Verilog 编译；
- 把编译器输出整理为带文件、行号、中文提示的结构化诊断。
"""

from .core import (
    APP_NAME,
    CheckResult,
    CheckerError,
    Diagnostic,
    compile_files,
    detect_modules,
    discover_sources,
    find_compiler,
    format_report,
    guess_top_module,
)

__all__ = [
    "APP_NAME",
    "CheckResult",
    "CheckerError",
    "Diagnostic",
    "compile_files",
    "detect_modules",
    "discover_sources",
    "find_compiler",
    "format_report",
    "guess_top_module",
]
__version__ = "1.0.0"
