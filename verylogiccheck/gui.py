"""轻量级 Tkinter 图形界面。"""

from __future__ import annotations

import ctypes
import os
import queue
import shutil
import subprocess
import threading
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .core import (
    APP_NAME,
    DEFAULT_STD,
    PROJECT_ROOT,
    STD_CHOICES,
    CheckResult,
    Diagnostic,
    compile_files,
    detect_modules,
    discover_sources,
    format_report,
    guess_top_module,
)


# 颜色尽量柔和，长时间看代码不刺眼。
COLOR_BG = "#f8fafc"
COLOR_MUTED = "#64748b"
COLOR_OK = "#166534"
COLOR_OK_BG = "#dcfce7"
COLOR_WARN = "#92400e"
COLOR_WARN_BG = "#fef3c7"
COLOR_ERROR = "#991b1b"
COLOR_ERROR_BG = "#fee2e2"
COLOR_PENDING = "#475569"


def _enable_dpi_awareness() -> None:
    if os.name != "nt":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


class CheckerApp(tk.Tk):
    def __init__(self, initial_dir: str | Path | None = None) -> None:
        super().__init__()
        self.withdraw()
        self.title(f"{APP_NAME}")
        self.geometry("1120x760")
        self.minsize(880, 600)
        self.configure(bg=COLOR_BG)

        self._queue: queue.Queue = queue.Queue()
        self._busy = False
        self._worker: threading.Thread | None = None
        self._files: list[Path] = []
        self._modules: dict[Path, list[str]] = {}
        self._result: CheckResult | None = None
        self._problem_items: dict[str, Diagnostic] = {}
        self._icon_image: tk.PhotoImage | None = None
        self._apply_window_icon()

        default_dir = Path(initial_dir) if initial_dir else Path.cwd()
        if initial_dir is None:
            try:
                if not discover_sources(default_dir) and (PROJECT_ROOT / "examples" / "ok").is_dir():
                    default_dir = PROJECT_ROOT / "examples" / "ok"
            except Exception:
                pass

        self.dir_var = tk.StringVar(value=str(default_dir))
        self.recursive_var = tk.BooleanVar(value=False)
        self.ignore_tb_var = tk.BooleanVar(value=False)
        self.std_var = tk.StringVar(value=DEFAULT_STD)
        self.top_var = tk.StringVar(value="")
        self.top_hint_var = tk.StringVar(value="顶层模块：自动判断")
        self.status_var = tk.StringVar(value="正在启动…")
        self.summary_var = tk.StringVar(value="")
        self.detail_var = tk.StringVar(value="选择一条问题可查看源码行和修复提示。")

        self._build_style()
        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.bind("<F5>", lambda _event: self.check_all())
        self.bind("<Control-o>", lambda _event: self.choose_directory())

        self.deiconify()
        self.after(150, self._startup)
        self.after(100, self._poll_queue)

    # ------------------------------------------------------------------
    # 界面
    # ------------------------------------------------------------------

    def _apply_window_icon(self) -> None:
        """使用 assets/icon.png 作为窗口和任务栏图标。"""

        icon_path = PROJECT_ROOT / "assets" / "icon.png"
        try:
            image = tk.PhotoImage(file=str(icon_path))
        except (tk.TclError, OSError):
            return
        # 原图分辨率很高，标题栏图标按约 256px 降采样即可。
        factor = max(1, image.width() // 256)
        if factor > 1:
            image = image.subsample(factor, factor)
        self._icon_image = image
        try:
            self.iconphoto(True, image)
        except tk.TclError:
            pass

    def _build_style(self) -> None:
        style = ttk.Style(self)
        for name in ("vista", "winnative", "clam"):
            if name in style.theme_names():
                try:
                    style.theme_use(name)
                    break
                except tk.TclError:
                    continue

        base_font = ("Microsoft YaHei UI", 9)
        style.configure(".", font=base_font)
        style.configure("Title.TLabel", font=("Microsoft YaHei UI", 17, "bold"), foreground="#0f172a")
        style.configure("Sub.TLabel", font=("Microsoft YaHei UI", 9), foreground=COLOR_MUTED)
        style.configure("Treeview", rowheight=26, font=base_font)
        style.configure("Treeview.Heading", font=("Microsoft YaHei UI", 9, "bold"))
        style.configure("Mono.TLabel", font=("Consolas", 9))
        style.configure("Primary.TButton", font=("Microsoft YaHei UI", 9, "bold"))

    def _build_ui(self) -> None:
        main = ttk.Frame(self, padding=(12, 10, 12, 8))
        main.pack(fill=tk.BOTH, expand=True)
        main.columnconfigure(0, weight=1)
        main.rowconfigure(3, weight=1)

        # 顶部标题
        header = ttk.Frame(main)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        header.columnconfigure(0, weight=1)
        ttk.Label(header, text="veryLogicCheck", style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(
            header,
            text="离线 Verilog 语法检查器 · 内置 Icarus Verilog · 自动定位语法错误",
            style="Sub.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(2, 0))

        # 目录栏
        path_row = ttk.Frame(main)
        path_row.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        path_row.columnconfigure(1, weight=1)
        ttk.Label(path_row, text="目录").grid(row=0, column=0, padx=(0, 6))
        self.path_entry = ttk.Entry(path_row, textvariable=self.dir_var)
        self.path_entry.grid(row=0, column=1, sticky="ew")
        self.path_entry.bind("<Return>", lambda _event: self.scan())
        ttk.Button(path_row, text="浏览…", command=self.choose_directory).grid(row=0, column=2, padx=(6, 0))
        ttk.Button(path_row, text="刷新列表", command=self.scan).grid(row=0, column=3, padx=(6, 0))
        self.check_all_btn = ttk.Button(
            path_row, text="检查全部", command=self.check_all, style="Primary.TButton"
        )
        self.check_all_btn.grid(row=0, column=4, padx=(6, 0))
        self.check_sel_btn = ttk.Button(path_row, text="检查选中", command=self.check_selected, state="disabled")
        self.check_sel_btn.grid(row=0, column=5, padx=(6, 0))

        # 选项栏
        options = ttk.Frame(main)
        options.grid(row=2, column=0, sticky="ew", pady=(0, 6))
        ttk.Label(options, text="标准").pack(side=tk.LEFT)
        self.std_box = ttk.Combobox(
            options, textvariable=self.std_var, values=STD_CHOICES, state="readonly", width=9
        )
        self.std_box.pack(side=tk.LEFT, padx=(4, 12))
        ttk.Checkbutton(options, text="包含子目录", variable=self.recursive_var, command=self.scan).pack(
            side=tk.LEFT, padx=(0, 8)
        )
        ttk.Checkbutton(options, text="忽略 testbench", variable=self.ignore_tb_var, command=self.scan).pack(
            side=tk.LEFT, padx=(0, 12)
        )
        ttk.Label(options, text="顶层模块").pack(side=tk.LEFT)
        self.top_entry = ttk.Entry(options, textvariable=self.top_var, width=12)
        self.top_entry.pack(side=tk.LEFT, padx=(4, 6))
        ttk.Label(options, textvariable=self.top_hint_var, style="Sub.TLabel").pack(side=tk.LEFT)

        # 主区域
        paned = ttk.PanedWindow(main, orient=tk.VERTICAL)
        paned.grid(row=3, column=0, sticky="nsew")

        files_frame = ttk.LabelFrame(paned, text="源文件", padding=(6, 4, 6, 6))
        self._build_files_tree(files_frame)
        paned.add(files_frame, weight=1)

        bottom = ttk.Notebook(paned)
        self._build_problem_tab(bottom)
        self._build_output_tab(bottom)
        self._build_report_tab(bottom)
        paned.add(bottom, weight=3)

        # 状态栏
        status = ttk.Frame(main)
        status.grid(row=4, column=0, sticky="ew", pady=(6, 0))
        status.columnconfigure(0, weight=1)
        self.progress = ttk.Progressbar(status, mode="indeterminate", length=120)
        self.progress.grid(row=0, column=2, padx=(8, 0))
        self.progress.grid_remove()
        ttk.Label(status, textvariable=self.status_var, style="Sub.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(status, textvariable=self.summary_var, style="Sub.TLabel").grid(row=0, column=1, sticky="e")

    def _build_files_tree(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(0, weight=1)
        columns = ("file", "modules", "status", "errors", "warnings")
        self.file_tree = ttk.Treeview(parent, columns=columns, show="headings", height=7, selectmode="extended")
        headings = {
            "file": ("文件", 380, "w"),
            "modules": ("module", 220, "w"),
            "status": ("状态", 110, "center"),
            "errors": ("错误", 55, "center"),
            "warnings": ("警告", 55, "center"),
        }
        for key, (text, width, anchor) in headings.items():
            self.file_tree.heading(key, text=text)
            self.file_tree.column(key, width=width, anchor=anchor, stretch=(key in ("file", "modules")))
        y_scroll = ttk.Scrollbar(parent, orient=tk.VERTICAL, command=self.file_tree.yview)
        self.file_tree.configure(yscrollcommand=y_scroll.set)
        self.file_tree.grid(row=0, column=0, sticky="nsew")
        y_scroll.grid(row=0, column=1, sticky="ns")
        self.file_tree.tag_configure("ok", foreground=COLOR_OK, background=COLOR_OK_BG)
        self.file_tree.tag_configure("warning", foreground=COLOR_WARN, background=COLOR_WARN_BG)
        self.file_tree.tag_configure("error", foreground=COLOR_ERROR, background=COLOR_ERROR_BG)
        self.file_tree.tag_configure("pending", foreground=COLOR_PENDING)
        self.file_tree.tag_configure("muted", foreground=COLOR_MUTED)
        self.file_tree.bind("<<TreeviewSelect>>", lambda _event: self._update_check_selected_state())
        self.file_tree.bind("<Double-1>", self._open_selected_file)

    def _build_problem_tab(self, notebook: ttk.Notebook) -> None:
        frame = ttk.Frame(notebook, padding=(6, 6, 6, 6))
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        columns = ("level", "location", "message", "hint")
        self.problem_tree = ttk.Treeview(frame, columns=columns, show="headings", height=10, selectmode="browse")
        settings = {
            "level": ("级别", 55, "center"),
            "location": ("位置", 170, "w"),
            "message": ("说明", 330, "w"),
            "hint": ("修复建议", 400, "w"),
        }
        for key, (text, width, anchor) in settings.items():
            self.problem_tree.heading(key, text=text)
            self.problem_tree.column(key, width=width, anchor=anchor, stretch=(key in ("message", "hint")))
        y_scroll = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=self.problem_tree.yview)
        self.problem_tree.configure(yscrollcommand=y_scroll.set)
        self.problem_tree.grid(row=0, column=0, sticky="nsew")
        y_scroll.grid(row=0, column=1, sticky="ns")
        self.problem_tree.tag_configure("error", foreground=COLOR_ERROR)
        self.problem_tree.tag_configure("warning", foreground=COLOR_WARN)
        self.problem_tree.tag_configure("info", foreground=COLOR_MUTED)
        self.problem_tree.bind("<<TreeviewSelect>>", self._on_problem_select)
        self.problem_tree.bind("<Double-1>", self._open_problem)

        detail = ttk.Label(
            frame,
            textvariable=self.detail_var,
            style="Sub.TLabel",
            justify=tk.LEFT,
            anchor="w",
            wraplength=1000,
        )
        detail.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(6, 0))

        actions = ttk.Frame(frame)
        actions.grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Button(actions, text="复制全部问题", command=self.copy_problems).pack(side=tk.LEFT)
        ttk.Button(actions, text="打开源文件", command=self.open_selected_problem).pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(actions, text="打开所在文件夹", command=self.open_selected_folder).pack(side=tk.LEFT, padx=(6, 0))

        notebook.add(frame, text="问题列表")

    def _build_output_tab(self, notebook: ttk.Notebook) -> None:
        frame = ttk.Frame(notebook, padding=(6, 6, 6, 6))
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        self.output_text = tk.Text(
            frame,
            wrap="none",
            font=("Consolas", 9),
            bg="#0f172a",
            fg="#e2e8f0",
            insertbackground="#e2e8f0",
            relief=tk.FLAT,
            padx=10,
            pady=8,
        )
        y_scroll = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=self.output_text.yview)
        x_scroll = ttk.Scrollbar(frame, orient=tk.HORIZONTAL, command=self.output_text.xview)
        self.output_text.configure(yscrollcommand=y_scroll.set, xscrollcommand=x_scroll.set)
        self.output_text.grid(row=0, column=0, sticky="nsew")
        y_scroll.grid(row=0, column=1, sticky="ns")
        x_scroll.grid(row=1, column=0, sticky="ew")
        self.output_text.configure(state=tk.DISABLED)

        actions = ttk.Frame(frame)
        actions.grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Button(actions, text="复制原始输出", command=lambda: self._copy(self.output_text.get("1.0", "end-1c"))).pack(
            side=tk.LEFT
        )
        notebook.add(frame, text="编译输出")

    def _build_report_tab(self, notebook: ttk.Notebook) -> None:
        frame = ttk.Frame(notebook, padding=(6, 6, 6, 6))
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        self.report_text = tk.Text(
            frame,
            wrap="word",
            font=("Consolas", 9),
            bg="#ffffff",
            fg="#0f172a",
            relief=tk.SOLID,
            borderwidth=1,
            padx=10,
            pady=8,
        )
        y_scroll = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=self.report_text.yview)
        self.report_text.configure(yscrollcommand=y_scroll.set)
        self.report_text.grid(row=0, column=0, sticky="nsew")
        y_scroll.grid(row=0, column=1, sticky="ns")
        self.report_text.configure(state=tk.DISABLED)

        actions = ttk.Frame(frame)
        actions.grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Button(actions, text="复制文本报告", command=self.copy_report).pack(side=tk.LEFT)
        ttk.Button(actions, text="保存报告…", command=self.save_report).pack(side=tk.LEFT, padx=(6, 0))
        notebook.add(frame, text="文本报告")

    # ------------------------------------------------------------------
    # 启动、扫描与检查
    # ------------------------------------------------------------------

    def _startup(self) -> None:
        self.scan(auto_check=True)

    def choose_directory(self) -> None:
        initial = self.dir_var.get() or str(Path.cwd())
        selected = filedialog.askdirectory(initialdir=initial, title="选择 Verilog 源码目录")
        if selected:
            self.dir_var.set(selected)
            self.scan(auto_check=True)

    def scan(self, auto_check: bool = False) -> None:
        root_text = self.dir_var.get().strip()
        if not root_text:
            self.status_var.set("请先选择目录。")
            return
        root = Path(root_text).expanduser()
        if not root.exists():
            self.status_var.set(f"目录不存在：{root}")
            return

        try:
            files = discover_sources(root, self.recursive_var.get(), self.ignore_tb_var.get())
        except Exception as exc:
            self.status_var.set(f"扫描失败：{exc}")
            return

        self._files = files
        self._modules = detect_modules(files)
        self._result = None
        self._rebuild_file_tree({}, {})
        self.problem_tree.delete(*self.problem_tree.get_children())
        self._problem_items.clear()
        self._set_text(self.output_text, "")
        self._set_text(self.report_text, "")
        self.detail_var.set("选择一条问题可查看源码行和修复提示。")

        top = guess_top_module(files)
        if top:
            self.top_hint_var.set(f"自动识别：{top}（留空即可）")
        elif files:
            self.top_hint_var.set("自动判断（未唯一识别）")
        else:
            self.top_hint_var.set("自动判断")

        if not files:
            self.status_var.set(f"在 {root} 中没有找到 .v / .sv 文件。")
            self.summary_var.set("")
            self._set_text(
                self.output_text,
                "没有找到 .v / .sv 文件。\n\n"
                "请把上机 Verilog 文件放到这个目录，或点击“浏览…”选择其他目录。\n"
                "如果文件在子目录中，请勾选“包含子目录”。",
            )
            return

        self.status_var.set(f"找到 {len(files)} 个文件，准备检查。")
        self.summary_var.set("")
        if auto_check:
            self.after(120, self.check_all)

    def _rebuild_file_tree(self, per_file: dict[Path, tuple[str, int, int, str]], notes: dict[Path, str]) -> None:
        self.file_tree.delete(*self.file_tree.get_children())
        root = Path(self.dir_var.get()).expanduser()
        root_is_file = root.is_file()
        for path in self._files:
            if root_is_file:
                shown = path.name
            else:
                try:
                    shown = str(path.relative_to(root.resolve()))
                except (ValueError, OSError):
                    shown = str(path)
            modules = ", ".join(self._modules.get(path, [])) or "-"
            status, errors, warnings, tag = per_file.get(path, ("待检查", 0, 0, "pending"))
            note = notes.get(path)
            if note:
                status = note
            values = (shown, modules, status, errors or "", warnings or "")
            self.file_tree.insert("", "end", iid=str(path), values=values, tags=(tag,))

    def _update_check_selected_state(self) -> None:
        state = "normal" if self.file_tree.selection() and not self._busy else "disabled"
        self.check_sel_btn.configure(state=state)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        state = "disabled" if busy else "normal"
        self.check_all_btn.configure(state=state)
        self.path_entry.configure(state=state)
        self.std_box.configure(state="disabled" if busy else "readonly")
        self.check_sel_btn.configure(state="disabled")
        if busy:
            self.progress.grid()
            self.progress.start(12)
        else:
            self.progress.stop()
            self.progress.grid_remove()
            self._update_check_selected_state()

    def check_all(self) -> None:
        self._start_check(self._files)

    def check_selected(self) -> None:
        selected = [Path(iid) for iid in self.file_tree.selection()]
        if not selected:
            messagebox.showinfo(APP_NAME, "请先在文件列表中选择要检查的文件。")
            return
        self._start_check(selected)

    def _start_check(self, files: list[Path]) -> None:
        if self._busy:
            return
        if not files:
            messagebox.showinfo(APP_NAME, "当前目录没有可检查的 .v / .sv 文件。")
            return
        root = Path(self.dir_var.get()).expanduser()
        options = dict(
            root=root,
            files=list(files),
            top=self.top_var.get().strip() or None,
            std=self.std_var.get(),
        )
        self._set_busy(True)
        self.status_var.set(f"正在检查 {len(files)} 个文件…")
        self.summary_var.set("")
        notes = {path: "检查中…" for path in self._files}
        self._rebuild_file_tree({}, notes)

        def worker() -> None:
            try:
                result = compile_files(**options)
                self._queue.put(("result", result))
            except Exception as exc:  # 防止线程内异常吞掉界面
                self._queue.put(("error", exc))

        self._worker = threading.Thread(target=worker, daemon=True)
        self._worker.start()

    def _poll_queue(self) -> None:
        try:
            while True:
                kind, payload = self._queue.get_nowait()
                if kind == "result":
                    self._on_result(payload)
                elif kind == "error":
                    self._on_worker_error(payload)
        except queue.Empty:
            pass
        self.after(120, self._poll_queue)

    def _on_worker_error(self, exc: Exception) -> None:
        self._set_busy(False)
        self.status_var.set(f"检查失败：{exc}")
        self._set_text(self.output_text, f"检查器内部错误：\n{exc}")
        messagebox.showerror(APP_NAME, f"检查器内部错误：\n{exc}")

    def _on_result(self, result: CheckResult) -> None:
        self._result = result
        self._set_busy(False)

        per_file: dict[Path, tuple[str, int, int, str]] = {}
        errors_by_file: dict[Path, int] = {}
        warnings_by_file: dict[Path, int] = {}
        global_errors = 0
        global_warnings = 0

        for diagnostic in result.diagnostics:
            path = diagnostic.resolved_path(result.root)
            if path is None:
                if diagnostic.severity == "error":
                    global_errors += 1
                elif diagnostic.severity == "warning":
                    global_warnings += 1
                continue
            try:
                path = path.resolve()
            except OSError:
                pass
            if diagnostic.severity == "error":
                errors_by_file[path] = errors_by_file.get(path, 0) + 1
            elif diagnostic.severity == "warning":
                warnings_by_file[path] = warnings_by_file.get(path, 0) + 1

        for path in self._files:
            key = path.resolve()
            errors = errors_by_file.get(key, 0)
            warnings = warnings_by_file.get(key, 0)
            if result.environment_error:
                status, tag = "环境错误", "error"
            elif result.timed_out:
                status, tag = "超时", "error"
            elif errors:
                status, tag = "未通过", "error"
            elif warnings:
                status, tag = "通过（警告）", "warning"
            else:
                status, tag = "通过", "ok"
            per_file[path] = (status, errors, warnings, tag)

        self._rebuild_file_tree(per_file, {})
        self._populate_problems(result)

        output = result.output.strip()
        if not output:
            if result.environment_error:
                output = result.environment_error
            elif result.ok:
                output = "编译成功，没有输出。"
            else:
                output = "编译器没有产生输出。"
        self._set_text(self.output_text, output)
        self._set_text(self.report_text, format_report(result, show_raw=True))

        if result.environment_error:
            self.status_var.set("环境错误：无法启动内置编译器。")
            self.summary_var.set("环境错误")
            messagebox.showerror(APP_NAME, result.environment_error)
            return

        if result.ok:
            self.status_var.set("检查完成：通过。")
            self.summary_var.set(
                f"{len(result.files)} 个文件 · {len(result.warnings)} 个警告 · {result.elapsed:.2f}s"
            )
        else:
            self.status_var.set(f"检查完成：发现 {len(result.errors)} 个错误。")
            self.summary_var.set(
                f"{len(result.files)} 个文件 · {len(result.errors)} 个错误 · "
                f"{len(result.warnings)} 个警告 · {result.elapsed:.2f}s"
            )

        if result.errors:
            for iid, diagnostic in self._problem_items.items():
                if diagnostic.severity == "error":
                    self.problem_tree.selection_set(iid)
                    self.problem_tree.focus(iid)
                    self.problem_tree.see(iid)
                    break

    def _populate_problems(self, result: CheckResult) -> None:
        self.problem_tree.delete(*self.problem_tree.get_children())
        self._problem_items.clear()
        severity_rank = {"error": 0, "warning": 1, "info": 2}
        diagnostics = sorted(
            result.diagnostics,
            key=lambda d: (
                severity_rank.get(d.severity, 9),
                d.file or "",
                d.line or 0,
                d.column or 0,
            ),
        )
        for index, diagnostic in enumerate(diagnostics):
            level = {"error": "错误", "warning": "警告", "info": "信息"}.get(diagnostic.severity, diagnostic.severity)
            hint = diagnostic.hint if diagnostic.severity != "info" else ""
            values = (level, diagnostic.display_location(result.root), diagnostic.message, hint)
            iid = f"problem_{index}"
            self.problem_tree.insert("", "end", iid=iid, values=values, tags=(diagnostic.severity,))
            self._problem_items[iid] = diagnostic

        if not diagnostics:
            self.detail_var.set("没有发现问题。")
        else:
            self.detail_var.set("选择一条问题可查看源码行和修复提示。双击可直接打开源文件。")

    # ------------------------------------------------------------------
    # 问题列表交互
    # ------------------------------------------------------------------

    def _selected_diagnostic(self) -> Diagnostic | None:
        selection = self.problem_tree.selection()
        if not selection:
            return None
        return self._problem_items.get(selection[0])

    def _on_problem_select(self, _event=None) -> None:
        diagnostic = self._selected_diagnostic()
        if not diagnostic:
            return
        parts = [f"{diagnostic.display_location(self._result.root if self._result else None)}  {diagnostic.message}"]
        if diagnostic.context:
            parts.append(f"> {diagnostic.context}")
        if diagnostic.hint:
            parts.append(f"提示：{diagnostic.hint}")
        self.detail_var.set("\n".join(parts))

    def _open_problem(self, _event=None) -> None:
        diagnostic = self._selected_diagnostic()
        if not diagnostic or not self._result:
            return
        path = diagnostic.resolved_path(self._result.root)
        if path and path.exists():
            self._open_in_editor(path, diagnostic.line)
        else:
            messagebox.showinfo(APP_NAME, "找不到对应的源文件。")

    def open_selected_problem(self) -> None:
        self._open_problem()

    def _open_selected_file(self, _event=None) -> None:
        selection = self.file_tree.selection()
        if len(selection) != 1:
            return
        path = Path(selection[0])
        if path.exists():
            self._open_in_editor(path)

    def open_selected_folder(self) -> None:
        diagnostic = self._selected_diagnostic()
        if diagnostic and self._result:
            path = diagnostic.resolved_path(self._result.root)
        elif self.file_tree.selection():
            path = Path(self.file_tree.selection()[0])
        else:
            path = Path(self.dir_var.get())
        if not path:
            return
        folder = path if path.is_dir() else path.parent
        try:
            if os.name == "nt":
                os.startfile(str(folder))  # type: ignore[attr-defined]
            elif os.name == "darwin":
                subprocess.Popen(["open", str(folder)])
            else:
                subprocess.Popen(["xdg-open", str(folder)])
        except Exception as exc:
            messagebox.showinfo(APP_NAME, f"无法打开文件夹：{exc}")

    def _open_in_editor(self, path: Path, line: int | None = None) -> None:
        candidates = []
        if os.name == "nt":
            candidates = ["code.cmd", "code", "notepad++.exe", "notepad++.cmd"]
        else:
            candidates = ["code", "code-insiders", "gedit", "kate"]
        for name in candidates:
            exe = shutil.which(name)
            if not exe:
                continue
            try:
                if "notepad++" in name.lower():
                    args = [exe]
                    if line:
                        args.append(f"-n{line}")
                    args.append(str(path))
                elif "code" in name.lower():
                    args = [exe, "--goto", f"{path}:{line or 1}"]
                else:
                    args = [exe, str(path)]
                subprocess.Popen(args, close_fds=True)
                return
            except OSError:
                continue
        try:
            if os.name == "nt":
                os.startfile(str(path))  # type: ignore[attr-defined]
            elif os.name == "darwin":
                subprocess.Popen(["open", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path)])
        except Exception as exc:
            messagebox.showinfo(APP_NAME, f"无法打开源文件：{exc}")

    # ------------------------------------------------------------------
    # 复制 / 保存
    # ------------------------------------------------------------------

    def _copy(self, text: str) -> None:
        if not text:
            return
        self.clipboard_clear()
        self.clipboard_append(text)
        self.update_idletasks()
        self.status_var.set("已复制到剪贴板。")

    def copy_problems(self) -> None:
        if not self._result or not self._result.diagnostics:
            self.status_var.set("没有可复制的问题。")
            return
        lines = []
        for diagnostic in self._result.diagnostics:
            level = {"error": "错误", "warning": "警告", "info": "信息"}.get(diagnostic.severity, diagnostic.severity)
            lines.append(f"[{level}] {diagnostic.display_location(self._result.root)}  {diagnostic.message}")
            if diagnostic.context:
                lines.append(f"    > {diagnostic.context}")
            if diagnostic.hint:
                lines.append(f"    提示：{diagnostic.hint}")
        self._copy("\n".join(lines))

    def copy_report(self) -> None:
        if not self._result:
            self.status_var.set("请先执行一次检查。")
            return
        self._copy(format_report(self._result, show_raw=True))

    def save_report(self) -> None:
        if not self._result:
            self.status_var.set("请先执行一次检查。")
            return
        initial = Path(self.dir_var.get()) / "verilog_check_report.txt"
        filename = filedialog.asksaveasfilename(
            title="保存检查报告",
            initialdir=str(initial.parent),
            initialfile=initial.name,
            defaultextension=".txt",
            filetypes=[("文本报告", "*.txt"), ("所有文件", "*.*")],
        )
        if not filename:
            return
        try:
            Path(filename).write_text(format_report(self._result, show_raw=True), encoding="utf-8")
            self.status_var.set(f"报告已保存：{filename}")
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"保存失败：{exc}")

    # ------------------------------------------------------------------
    # 工具
    # ------------------------------------------------------------------

    @staticmethod
    def _set_text(widget: tk.Text, text: str) -> None:
        widget.configure(state=tk.NORMAL)
        widget.delete("1.0", tk.END)
        if text:
            widget.insert("1.0", text)
        widget.configure(state=tk.DISABLED)


def run(initial_dir: str | Path | None = None) -> int:
    _enable_dpi_awareness()
    app = CheckerApp(initial_dir)
    app.mainloop()
    return 0
