"""核心逻辑：发现源文件、调用 Icarus Verilog、解析诊断信息。"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

APP_NAME = "veryLogicCheck"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BUNDLED_RUNTIME = PROJECT_ROOT / "runtime" / "iverilog"
SOURCE_SUFFIXES = {".v", ".sv"}
HEADER_SUFFIXES = {".vh", ".svh"}
IGNORED_DIRS = {
    ".git",
    ".svn",
    ".hg",
    ".idea",
    ".vscode",
    "__pycache__",
    "node_modules",
    "runtime",
    "runs",
    "build",
    "out",
    ".venv",
    "venv",
}
DEFAULT_STD = "2005"
STD_CHOICES = ("1995", "2001", "2005", "2005-sv", "2009", "2012")
RUNTIME_VERSION = "iverilog-12.0-20220611"


class CheckerError(RuntimeError):
    """检查器自身的环境或参数错误。"""


@dataclass
class Diagnostic:
    """一条编译器诊断。"""

    file: str | None
    line: int | None
    column: int | None
    severity: str  # error / warning / info
    message: str
    hint: str = ""
    raw: str = ""
    context: str = ""

    def to_dict(self) -> dict:
        return {
            "file": self.file,
            "line": self.line,
            "column": self.column,
            "severity": self.severity,
            "message": self.message,
            "hint": self.hint,
            "context": self.context,
            "raw": self.raw,
        }

    def display_location(self, root: Path | None = None) -> str:
        if not self.file:
            return "全局" if not self.line else f"第 {self.line} 行"
        path = Path(self.file)
        if root:
            try:
                path = path.resolve().relative_to(root.resolve())
            except (ValueError, OSError):
                pass
        text = str(path)
        if self.line:
            text += f":{self.line}"
            if self.column:
                text += f":{self.column}"
        return text

    def resolved_path(self, root: Path | None = None) -> Path | None:
        if not self.file:
            return None
        path = Path(self.file)
        if not path.is_absolute() and root:
            path = root / path
        return path


@dataclass
class CheckResult:
    """一次完整检查的结果。"""

    root: Path
    files: list[Path]
    compiler: str | None
    bundled: bool
    command: list[str] = field(default_factory=list)
    returncode: int | None = None
    diagnostics: list[Diagnostic] = field(default_factory=list)
    output: str = ""
    elapsed: float = 0.0
    timed_out: bool = False
    environment_error: str | None = None

    @property
    def errors(self) -> list[Diagnostic]:
        return [d for d in self.diagnostics if d.severity == "error"]

    @property
    def warnings(self) -> list[Diagnostic]:
        return [d for d in self.diagnostics if d.severity == "warning"]

    @property
    def ok(self) -> bool:
        return (
            self.environment_error is None
            and not self.timed_out
            and self.returncode == 0
            and not self.errors
        )

    @property
    def status_text(self) -> str:
        if self.environment_error:
            return "环境错误"
        if self.timed_out:
            return "检查超时"
        if self.ok:
            return "通过" if not self.warnings else "通过（有警告）"
        return "未通过"

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "status": self.status_text,
            "root": str(self.root),
            "files": [str(p) for p in self.files],
            "compiler": self.compiler,
            "bundled": self.bundled,
            "command": self.command,
            "returncode": self.returncode,
            "elapsed": round(self.elapsed, 3),
            "timed_out": self.timed_out,
            "environment_error": self.environment_error,
            "errors": len(self.errors),
            "warnings": len(self.warnings),
            "diagnostics": [d.to_dict() for d in self.diagnostics],
            "output": self.output,
        }


# ---------------------------------------------------------------------------
# 源文件发现
# ---------------------------------------------------------------------------


def _is_ignored(path: Path) -> bool:
    return any(part in IGNORED_DIRS or part.startswith(".") for part in path.parts)


def discover_sources(
    root: Path | str,
    recursive: bool = False,
    ignore_testbench: bool = False,
) -> list[Path]:
    """返回目录下需要参与编译的 .v / .sv 文件。"""

    root = Path(root).expanduser().resolve()
    if root.is_file():
        return [root] if root.suffix.lower() in SOURCE_SUFFIXES else []

    if not root.exists():
        raise CheckerError(f"目录不存在：{root}")
    if not root.is_dir():
        raise CheckerError(f"不是目录：{root}")

    files: list[Path] = []
    iterator: Iterable[Path]
    if recursive:
        iterator = root.rglob("*")
    else:
        iterator = root.iterdir()

    for path in iterator:
        try:
            if not path.is_file():
                continue
            rel = path.relative_to(root)
        except (OSError, ValueError):
            continue
        if _is_ignored(rel):
            continue
        if path.suffix.lower() not in SOURCE_SUFFIXES:
            continue
        if ignore_testbench and _looks_like_testbench(path.name):
            continue
        files.append(path)

    return sorted(files, key=lambda p: (str(p.parent).lower(), p.name.lower()))


def _looks_like_testbench(name: str) -> bool:
    lowered = name.lower()
    stem = os.path.splitext(lowered)[0]
    return (
        stem.startswith("tb_")
        or stem.startswith("tb.")
        or stem.endswith("_tb")
        or stem.startswith("testbench")
        or stem.startswith("test_")
    )


_MODULE_RE = re.compile(r"\bmodule\s+([A-Za-z_]\w*)", re.IGNORECASE)
_ENDMODULE_RE = re.compile(r"\bendmodule\b", re.IGNORECASE)


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    text = re.sub(r"//[^\n]*", " ", text)
    return text


def detect_modules(files: Sequence[Path]) -> dict[Path, list[str]]:
    """粗略提取每个文件中的 module 名（用于界面展示与顶层猜测）。"""

    result: dict[Path, list[str]] = {}
    for path in files:
        try:
            text = read_text_any(path)
        except OSError:
            result[path] = []
            continue
        names = _MODULE_RE.findall(_strip_comments(text))
        result[path] = list(dict.fromkeys(names))
    return result


def guess_top_module(files: Sequence[Path]) -> str | None:
    """如果工程中只有一个未被实例化的模块，就返回它。"""

    modules = detect_modules(files)
    all_names = {name for names in modules.values() for name in names}
    if not all_names:
        return None

    instantiated: set[str] = set()
    for path in files:
        try:
            text = _strip_comments(read_text_any(path))
        except OSError:
            continue
        # 去掉声明本身，避免把 module foo 当成实例化。
        body = re.sub(r"\bmodule\s+\w+", " ", text, flags=re.I)
        for name in all_names:
            if re.search(rf"\b{re.escape(name)}\b", body):
                instantiated.add(name)

    roots = sorted(all_names - instantiated)
    if len(roots) == 1:
        return roots[0]
    return None


def read_text_any(path: Path) -> str:
    """尽量兼容 UTF-8 / GBK / UTF-16 源码。"""

    return _decode_source_bytes(Path(path).read_bytes())


def _decode_source_bytes(data: bytes) -> str:
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig", errors="replace")
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            pass
    if b"\x00" in data[:128]:
        for encoding in ("utf-16-le", "utf-16-be"):
            try:
                return data.decode(encoding)
            except UnicodeDecodeError:
                continue
    for encoding in ("utf-8", "gb18030", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _needs_staging(files: Sequence[Path], root: Path) -> bool:
    """BOM、UTF-16 或 GBK 源码会让 Icarus 12 的解析器出错，需要先转成无 BOM UTF-8。"""

    candidates: list[Path] = list(files)
    try:
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in HEADER_SUFFIXES:
                continue
            try:
                rel = path.relative_to(root)
            except ValueError:
                continue
            if not _is_ignored(rel):
                candidates.append(path)
    except OSError:
        pass

    for path in candidates:
        try:
            data = path.read_bytes()
        except OSError:
            continue
        if data.startswith((b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff")):
            return True
        if b"\x00" in data[:128]:
            return True
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            return True
    return False


def _stage_sources(
    files: Sequence[Path],
    root: Path,
    include_dirs: Sequence[Path],
) -> tuple[Path, list[Path], list[Path]]:
    """把工程复制到临时目录并统一转成无 BOM UTF-8。

    返回 (临时根目录, 临时源文件列表, 临时 include 目录列表)。
    """

    stage_root = Path(tempfile.mkdtemp(prefix="verylogiccheck_src_"))

    def staged_path(path: Path) -> Path:
        try:
            rel = path.relative_to(root)
        except ValueError:
            rel = Path(path.name)
        dest = stage_root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(_decode_source_bytes(path.read_bytes()).encode("utf-8"))
        return dest

    staged_files = [staged_path(path) for path in files]

    # 把工程内的头文件一起复制，保证 `include "xxx.vh" 能找到。
    try:
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in HEADER_SUFFIXES:
                continue
            try:
                rel = path.relative_to(root)
            except ValueError:
                continue
            if _is_ignored(rel):
                continue
            dest = stage_root / rel
            if not dest.exists():
                staged_path(path)
    except OSError:
        pass

    staged_includes: list[Path] = []
    for directory in include_dirs:
        try:
            rel = directory.relative_to(root)
            staged = stage_root / rel
        except ValueError:
            # 外部 include 目录保持原路径；其中的头文件编码问题较少见。
            staged = directory
        if staged not in staged_includes:
            staged_includes.append(staged)

    return stage_root, staged_files, staged_includes


def _replace_stage_paths(text: str, stage_root: Path, original_root: Path) -> str:
    if not text:
        return text
    variants = {
        str(stage_root),
        str(stage_root).replace("\\", "/"),
        str(stage_root).replace("/", "\\"),
    }
    for variant in sorted(variants, key=len, reverse=True):
        if variant:
            text = text.replace(variant, str(original_root))
    return text


# ---------------------------------------------------------------------------
# 编译器定位与运行时缓存
# ---------------------------------------------------------------------------


def _has_space(path: Path) -> bool:
    return " " in str(path)


def _runtime_cache_dir() -> Path:
    bases = [
        Path(os.environ.get("LOCALAPPDATA", "")),
        Path(os.environ.get("PUBLIC", r"C:\Users\Public")),
        Path(tempfile.gettempdir()),
    ]
    for base in bases:
        if not str(base):
            continue
        candidate = base / "veryLogicCheck" / "runtime" / RUNTIME_VERSION
        if not _has_space(candidate):
            return candidate
    return Path(tempfile.gettempdir()) / "veryLogicCheck" / RUNTIME_VERSION


def _stage_runtime(source: Path) -> Path:
    """Icarus 的 Windows 版在包含空格的安装路径下会调用失败。

    如果项目路径包含空格，就把随包运行时复制到无空格的本地缓存目录。
    """

    if not _has_space(source):
        return source

    destination = _runtime_cache_dir()
    if _has_space(destination):
        raise CheckerError(
            "项目路径和本地缓存路径都包含空格，Icarus 无法稳定运行。"
            "请把项目移动到不含空格的路径，或设置 VERILOG_RUNTIME 指向无空格的运行时目录。"
        )
    marker = destination / ".ready"
    if marker.is_file() and (destination / "bin" / "iverilog.exe").is_file():
        return destination

    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source, destination, dirs_exist_ok=True)
        marker.write_text(str(source), encoding="utf-8")
        return destination
    except OSError as exc:
        raise CheckerError(f"无法把内置运行时复制到无空格缓存目录：{exc}") from exc


def _candidate_runtime_roots() -> list[tuple[Path, bool]]:
    roots: list[tuple[Path, bool]] = []
    explicit = os.environ.get("VERILOG_RUNTIME")
    if explicit:
        roots.append((Path(explicit).expanduser(), False))
    roots.append((BUNDLED_RUNTIME, True))
    return roots


def find_compiler(explicit: str | Path | None = None) -> tuple[str, Path | None, bool]:
    """返回 (iverilog 可执行文件, lib/ivl 目录, 是否使用内置运行时)。"""

    def inspect(candidate: Path, bundled: bool) -> tuple[str, Path | None, bool] | None:
        candidate = candidate.expanduser()
        if candidate.is_dir():
            # 既支持传入安装根目录，也支持直接传入 bin 目录。
            for sub in (
                candidate / "bin" / "iverilog.exe",
                candidate / "iverilog.exe",
                candidate / "bin" / "iverilog",
                candidate / "iverilog",
            ):
                if sub.is_file():
                    candidate = sub
                    break
            else:
                return None
        if not candidate.is_file():
            return None
        root = candidate.parent.parent
        lib = root / "lib" / "ivl"
        return str(candidate), (lib if lib.is_dir() else None), bundled

    if explicit:
        found = inspect(Path(explicit), False)
        if not found:
            raise CheckerError(f"指定的编译器不存在：{explicit}")
        return found

    for root, bundled in _candidate_runtime_roots():
        if not root.is_dir():
            continue
        staged = _stage_runtime(root)
        found = inspect(staged, bundled)
        if found:
            return found

    on_path = shutil.which("iverilog")
    if on_path:
        found = inspect(Path(on_path), False)
        if found:
            return found

    raise CheckerError(
        "未找到 Icarus Verilog。请确认 runtime/iverilog 目录完整，"
        "或安装 Icarus 后把它加入 PATH。"
    )


# ---------------------------------------------------------------------------
# 编译与诊断解析
# ---------------------------------------------------------------------------

_LOCATION_RE = re.compile(r"^(?P<file>.+?):(?P<line>\d+)(?::(?P<column>\d+))?:\s*(?P<message>.*)$")
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")

_HINTS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"syntax error", re.I),
        "语法错误：检查该行及上一行附近是否缺少分号、逗号、括号，或关键字拼写错误。",
    ),
    (
        re.compile(r"invalid module item", re.I),
        "模块内部出现了非法条目：常见原因是上一行缺少分号，或 begin/end 不匹配。",
    ),
    (
        re.compile(r"unknown module type", re.I),
        "未知模块：模块名拼写错误，或实现该模块的 .v 文件没有一起参与编译。",
    ),
    (
        re.compile(r"unable to find the root module|root module .* not found", re.I),
        "找不到指定的顶层模块：检查“顶层模块”名称拼写，或留空让工具自动判断。",
    ),
    (
        re.compile(r"unable to bind wire|unable to bind reg|unable to bind memory", re.I),
        "信号绑定失败：检查信号是否声明、位宽是否匹配、端口方向是否正确。",
    ),
    (
        re.compile(r"implicit definition of wire", re.I),
        "出现了隐式 wire：建议显式声明该信号（wire/reg/logic），避免位宽意外变成 1 位。",
    ),
    (
        re.compile(r"already declared|already defined", re.I),
        "重复声明：同一作用域内信号、模块或参数被声明了多次。",
    ),
    (
        re.compile(r"not a port|is not a port", re.I),
        "端口不存在：实例化时连接的端口名与模块定义不一致。",
    ),
    (
        re.compile(r"wrong number of ports|port count", re.I),
        "端口数量不匹配：检查模块实例化时的端口连接。",
    ),
    (
        re.compile(r"can ?not find file|no such file|failed to open", re.I),
        "找不到文件：检查 `include 路径、文件名和大小写。",
    ),
    (
        re.compile(r"macro .*undefined|undefined macro", re.I),
        "宏未定义：检查 `define 或命令行 -D 参数。",
    ),
    (
        re.compile(r"malformed statement", re.I),
        "语句格式错误：检查 always/if/begin-end 结构是否完整。",
    ),
    (
        re.compile(r"requires SystemVerilog|SystemVerilog", re.I),
        "该语法需要 SystemVerilog：请把“标准”切换为 2012（或使用 --std 2012）。",
    ),
    (
        re.compile(r"unexpected token|expecting", re.I),
        "出现意外符号：通常由上一行缺少分号、括号不匹配或关键字拼写错误引起。",
    ),
    (
        re.compile(r"constant selects|not a constant", re.I),
        "常量/位选表达式错误：检查位宽、索引范围和参数定义。",
    ),
    (
        re.compile(r"port .* requires an expression", re.I),
        "端口连接不完整：检查实例化时是否漏接了信号。",
    ),
]

_WARNING_HINTS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"implicit definition of wire", re.I),
        "隐式 wire 容易导致位宽错误，建议显式声明。",
    ),
    (
        re.compile(r"timescale", re.I),
        "建议在文件开头添加 `timescale 1ns / 1ps，避免仿真时间单位不一致。",
    ),
    (
        re.compile(r"inconsistent", re.I),
        "存在不一致的声明或连接，建议核对位宽和端口。",
    ),
]


def _hint_for(message: str, severity: str) -> str:
    table = _WARNING_HINTS if severity == "warning" else _HINTS
    for pattern, hint in table:
        if pattern.search(message):
            return hint
    if severity == "error":
        return "请根据编译器提示检查对应位置的语法和模块连接。"
    return ""


def _severity_for(message: str) -> str:
    lowered = message.lower()
    if "warning" in lowered:
        return "warning"
    if "error" in lowered or "syntax error" in lowered or lowered.startswith("sorry"):
        return "error"
    return "info"


def _source_context(path: Path, line: int | None) -> str:
    if not line or line < 1:
        return ""
    try:
        lines = read_text_any(path).splitlines()
    except OSError:
        return ""
    if line > len(lines):
        return ""
    return lines[line - 1].rstrip()[:240]


def _decode_output(data: bytes) -> str:
    for encoding in ("utf-8", "gb18030", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def parse_output(output: str, root: Path) -> list[Diagnostic]:
    """把 Icarus 的文本输出解析为结构化诊断。"""

    diagnostics: list[Diagnostic] = []
    seen: set[tuple] = set()

    for raw_line in output.splitlines():
        line_text = _ANSI_RE.sub("", raw_line).strip()
        if not line_text:
            continue
        if line_text in {"I give up.", "PARSING INPUT", "LOCATING TOP-LEVEL MODULES"}:
            continue

        match = _LOCATION_RE.match(line_text)
        if match:
            file_text = match.group("file").strip()
            # 排除 "2 error(s) during elaboration." 之类的汇总行。
            if re.fullmatch(r"\d+", file_text):
                continue
            line_no = int(match.group("line"))
            column = int(match.group("column")) if match.group("column") else None
            message = match.group("message").strip()
            severity = _severity_for(message)
            if not message:
                continue
            path = Path(file_text)
            if not path.is_absolute():
                path = root / path
            context = _source_context(path, line_no)
            key = (str(path).lower(), line_no, column, severity, message)
            if key in seen:
                continue
            seen.add(key)
            diagnostics.append(
                Diagnostic(
                    file=file_text,
                    line=line_no,
                    column=column,
                    severity=severity,
                    message=message,
                    hint=_hint_for(message, severity),
                    raw=raw_line.strip(),
                    context=context,
                )
            )
            continue

        lowered = line_text.lower()
        if lowered.startswith("no top level modules"):
            key = (None, None, None, "error", line_text)
            if key not in seen:
                seen.add(key)
                diagnostics.append(
                    Diagnostic(
                        file=None,
                        line=None,
                        column=None,
                        severity="error",
                        message=line_text,
                        hint="没有找到顶层模块：确认文件里有完整的 module … endmodule，或用 --top 指定顶层模块名。",
                        raw=raw_line.strip(),
                    )
                )
            continue

        if lowered.startswith(("error:", "sorry:", "warning:")):
            severity = _severity_for(line_text)
            key = (None, None, None, severity, line_text)
            if key in seen:
                continue
            seen.add(key)
            diagnostics.append(
                Diagnostic(
                    file=None,
                    line=None,
                    column=None,
                    severity=severity,
                    message=line_text,
                    hint=_hint_for(line_text, severity),
                    raw=raw_line.strip(),
                )
            )
    return diagnostics


def _build_command(
    compiler: str,
    lib_dir: Path | None,
    files: Sequence[Path],
    *,
    std: str,
    top: str | None,
    defines: Sequence[str],
    include_dirs: Sequence[Path],
    extra_args: Sequence[str],
) -> list[str]:
    command = [compiler]
    if lib_dir:
        command += ["-B", str(lib_dir)]
    command += ["-g", std, "-t", "null"]
    for define in defines:
        if define:
            command.append(f"-D{define}")
    for directory in include_dirs:
        command += ["-I", str(directory)]
    if top:
        command += ["-s", top]
    command += list(extra_args)
    command += [str(path) for path in files]
    return command


def compile_files(
    root: Path | str,
    files: Sequence[Path | str] | None = None,
    *,
    recursive: bool = False,
    ignore_testbench: bool = False,
    top: str | None = None,
    std: str = DEFAULT_STD,
    defines: Sequence[str] = (),
    include_dirs: Sequence[Path | str] = (),
    extra_args: Sequence[str] = (),
    timeout: float = 60.0,
    compiler: str | Path | None = None,
) -> CheckResult:
    """编译给定源文件并返回结构化结果。

    使用 `-t null` 目标：完成预处理、语法分析和详细展开，但不生成仿真文件。
    """

    root = Path(root).expanduser().resolve()
    if std not in STD_CHOICES:
        raise CheckerError(f"不支持的 Verilog 标准：{std}")

    single_file: Path | None = None
    if root.is_file():
        single_file = root
        root = root.parent

    if files is None:
        source_files = [single_file] if single_file else discover_sources(root, recursive, ignore_testbench)
    else:
        source_files = []
        for item in files:
            path = Path(item)
            if not path.is_absolute():
                path = root / path
            source_files.append(path.resolve())

    if not source_files:
        return CheckResult(
            root=root,
            files=[],
            compiler=None,
            bundled=False,
            environment_error="没有找到 .v / .sv 文件。请把 Verilog 文件放到目标目录，或选择其他目录。",
        )

    started = time.perf_counter()
    try:
        compiler_path, lib_dir, bundled = find_compiler(compiler)
    except CheckerError as exc:
        return CheckResult(
            root=root,
            files=source_files,
            compiler=None,
            bundled=False,
            environment_error=str(exc),
            elapsed=time.perf_counter() - started,
        )

    includes: list[Path] = []
    for item in include_dirs:
        path = Path(item)
        if not path.is_absolute():
            path = root / path
        includes.append(path.resolve())
    if root not in includes:
        includes.insert(0, root)

    stage_dir: Path | None = None
    run_root = root
    run_files: list[Path] = list(source_files)
    run_includes: list[Path] = list(includes)
    try:
        if _needs_staging(source_files, root):
            stage_dir, run_files, run_includes = _stage_sources(source_files, root, includes)
            run_root = stage_dir
    except OSError as exc:
        return CheckResult(
            root=root,
            files=source_files,
            compiler=compiler_path,
            bundled=bundled,
            environment_error=f"准备源码临时副本失败：{exc}",
            elapsed=time.perf_counter() - started,
        )

    command = _build_command(
        compiler_path,
        lib_dir,
        run_files,
        std=std,
        top=top.strip() if top else None,
        defines=defines,
        include_dirs=run_includes,
        extra_args=extra_args,
    )
    display_command = command
    if stage_dir is not None:
        display_command = [_replace_stage_paths(str(item), stage_dir, root) for item in command]

    env = os.environ.copy()
    env["PATH"] = str(Path(compiler_path).parent) + os.pathsep + env.get("PATH", "")
    temp_dir = tempfile.mkdtemp(prefix="verylogiccheck_")
    env["TEMP"] = env["TMP"] = temp_dir

    timeout_flag = False
    output_text = ""
    returncode: int | None = None

    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        completed = subprocess.run(
            command,
            cwd=str(run_root),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            creationflags=creationflags,
        )
        returncode = completed.returncode
        stdout = _decode_output(completed.stdout)
        stderr = _decode_output(completed.stderr)
        output_text = "\n".join(part for part in (stdout.strip(), stderr.strip()) if part)
    except subprocess.TimeoutExpired as exc:
        timeout_flag = True
        pieces = []
        for stream in (exc.stdout, exc.stderr):
            if isinstance(stream, bytes):
                pieces.append(_decode_output(stream))
            elif stream:
                pieces.append(str(stream))
        output_text = "\n".join(piece.strip() for piece in pieces if piece.strip())
    except OSError as exc:
        return CheckResult(
            root=root,
            files=source_files,
            compiler=compiler_path,
            bundled=bundled,
            command=display_command,
            environment_error=f"无法启动编译器：{exc}",
            elapsed=time.perf_counter() - started,
        )
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
        if stage_dir is not None:
            shutil.rmtree(stage_dir, ignore_errors=True)

    if stage_dir is not None:
        output_text = _replace_stage_paths(output_text, stage_dir, root)

    diagnostics = parse_output(output_text, root)

    if timeout_flag:
        diagnostics.insert(
            0,
            Diagnostic(
                file=None,
                line=None,
                column=None,
                severity="error",
                message=f"编译超过 {timeout:g} 秒，已终止。",
                hint="代码中可能存在极深的递归实例化或预处理器循环，请检查生成语句和宏。",
            ),
        )
    elif returncode not in (0, None):
        if not any(d.severity == "error" for d in diagnostics):
            diagnostics.append(
                Diagnostic(
                    file=None,
                    line=None,
                    column=None,
                    severity="error",
                    message=f"编译器异常退出（返回码 {returncode}），但没有给出具体错误。",
                    hint="请查看“编译输出”中的原始信息。",
                )
            )
    result = CheckResult(
        root=root,
        files=source_files,
        compiler=compiler_path,
        bundled=bundled,
        command=display_command,
        returncode=returncode,
        diagnostics=diagnostics,
        output=output_text,
        elapsed=time.perf_counter() - started,
        timed_out=timeout_flag,
    )
    return result


# ---------------------------------------------------------------------------
# 文本报告
# ---------------------------------------------------------------------------


def format_report(result: CheckResult, *, show_raw: bool = False) -> str:
    lines: list[str] = []
    lines.append(f"{APP_NAME} — 检查报告")
    lines.append(f"目录：{result.root}")
    lines.append(f"编译器：{result.compiler or '未找到'}" + ("（内置）" if result.bundled else ""))
    lines.append(f"文件：{len(result.files)} 个")
    if result.files:
        for path in result.files:
            try:
                shown = path.relative_to(result.root)
            except ValueError:
                shown = path
            lines.append(f"  - {shown}")
    lines.append(f"结果：{result.status_text} — {len(result.errors)} 个错误，{len(result.warnings)} 个警告，耗时 {result.elapsed:.2f}s")
    if result.environment_error:
        lines.append("")
        lines.append(f"环境错误：{result.environment_error}")

    if result.diagnostics:
        lines.append("")
        lines.append("问题列表：")
        for index, diagnostic in enumerate(result.diagnostics, 1):
            level = {"error": "错误", "warning": "警告", "info": "信息"}.get(diagnostic.severity, diagnostic.severity)
            lines.append(f"{index}. [{level}] {diagnostic.display_location(result.root)}")
            lines.append(f"   {diagnostic.message}")
            if diagnostic.context:
                lines.append(f"   > {diagnostic.context}")
            if diagnostic.hint:
                lines.append(f"   提示：{diagnostic.hint}")

    if show_raw and result.output.strip():
        lines.append("")
        lines.append("原始编译输出：")
        lines.append(result.output.rstrip())

    return "\n".join(lines)


def result_to_json(result: CheckResult, *, indent: int = 2) -> str:
    return json.dumps(result.to_dict(), ensure_ascii=False, indent=indent)
