from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from verylogiccheck.core import (
    BUNDLED_RUNTIME,
    compile_files,
    detect_modules,
    discover_sources,
    guess_top_module,
    parse_output,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class ParseOutputTests(unittest.TestCase):
    def test_windows_absolute_path(self):
        output = r"D:\AI workplace\p5\mips.v:12:5: error: Unexpected token"
        diagnostics = parse_output(output, Path(r"D:\AI workplace\p5"))
        self.assertEqual(len(diagnostics), 1)
        self.assertEqual(diagnostics[0].file, r"D:\AI workplace\p5\mips.v")
        self.assertEqual(diagnostics[0].line, 12)
        self.assertEqual(diagnostics[0].column, 5)
        self.assertEqual(diagnostics[0].severity, "error")
        self.assertIn("意外符号", diagnostics[0].hint)

    def test_syntax_error_is_error(self):
        diagnostics = parse_output("mips.v:10: syntax error", PROJECT_ROOT)
        self.assertEqual(len(diagnostics), 1)
        self.assertEqual(diagnostics[0].severity, "error")
        self.assertIn("语法错误", diagnostics[0].hint)

    def test_unknown_module_hint(self):
        output = "top.v:3: error: Unknown module type: alu"
        diagnostics = parse_output(output, PROJECT_ROOT)
        self.assertEqual(len(diagnostics), 1)
        self.assertIn("未知模块", diagnostics[0].hint)

    def test_global_error(self):
        diagnostics = parse_output("error: Failed to open 'code.txt'", PROJECT_ROOT)
        self.assertEqual(len(diagnostics), 1)
        self.assertIsNone(diagnostics[0].file)
        self.assertEqual(diagnostics[0].severity, "error")

    def test_deduplicate(self):
        output = "a.v:1: syntax error\na.v:1: syntax error\n"
        diagnostics = parse_output(output, PROJECT_ROOT)
        self.assertEqual(len(diagnostics), 1)


class DiscoverTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="verylogiccheck_test_")
        self.root = Path(self.temp.name)
        (self.root / "a.v").write_text("module a; endmodule\n", encoding="utf-8")
        (self.root / "b.sv").write_text("module b; endmodule\n", encoding="utf-8")
        (self.root / "c.vh").write_text("// header\n", encoding="utf-8")
        (self.root / "tb_a.v").write_text("module tb_a; endmodule\n", encoding="utf-8")
        (self.root / "sub").mkdir()
        (self.root / "sub" / "d.v").write_text("module d; endmodule\n", encoding="utf-8")
        (self.root / "runtime").mkdir()
        (self.root / "runtime" / "e.v").write_text("module e; endmodule\n", encoding="utf-8")
        (self.root / ".hidden").mkdir()
        (self.root / ".hidden" / "f.v").write_text("module f; endmodule\n", encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def test_non_recursive_excludes_headers_and_ignored_dirs(self):
        names = [p.name for p in discover_sources(self.root)]
        self.assertEqual(names, ["a.v", "b.sv", "tb_a.v"])

    def test_recursive(self):
        names = [p.name for p in discover_sources(self.root, recursive=True)]
        self.assertEqual(names, ["a.v", "b.sv", "tb_a.v", "d.v"])

    def test_ignore_testbench(self):
        names = [p.name for p in discover_sources(self.root, recursive=True, ignore_testbench=True)]
        self.assertEqual(names, ["a.v", "b.sv", "d.v"])

    def test_single_file(self):
        files = discover_sources(self.root / "a.v")
        self.assertEqual(files, [(self.root / "a.v").resolve()])


class ModuleTests(unittest.TestCase):
    def test_detect_and_guess_top(self):
        with tempfile.TemporaryDirectory(prefix="verylogiccheck_mod_") as temp:
            root = Path(temp)
            (root / "top.v").write_text(
                "module top; wire x; sub u_sub(.x(x)); endmodule\n", encoding="utf-8"
            )
            (root / "sub.v").write_text("module sub(output x); assign x = 1'b0; endmodule\n", encoding="utf-8")
            files = discover_sources(root)
            modules = detect_modules(files)
            self.assertEqual(modules[(root / "top.v").resolve()], ["top"])
            self.assertEqual(modules[(root / "sub.v").resolve()], ["sub"])
            self.assertEqual(guess_top_module(files), "top")


@unittest.skipUnless((BUNDLED_RUNTIME / "bin" / "iverilog.exe").is_file(), "缺少内置 Icarus 运行时")
class CompileTests(unittest.TestCase):
    def test_ok_example(self):
        result = compile_files(PROJECT_ROOT / "examples" / "ok")
        self.assertTrue(result.ok, result.output)
        self.assertEqual(result.errors, [])

    def test_error_example(self):
        result = compile_files(PROJECT_ROOT / "examples" / "error")
        self.assertFalse(result.ok)
        self.assertGreaterEqual(len(result.errors), 1)
        self.assertTrue(any(d.line for d in result.errors))

    def test_multi_file_with_explicit_top(self):
        result = compile_files(PROJECT_ROOT / "examples" / "multi", top="top")
        self.assertTrue(result.ok, result.output)

    def test_ignore_testbench(self):
        result = compile_files(PROJECT_ROOT / "examples" / "multi", ignore_testbench=True)
        self.assertTrue(result.ok, result.output)

    def test_utf8_bom_source(self):
        with tempfile.TemporaryDirectory(prefix="verylogiccheck_bom_") as temp:
            path = Path(temp) / "bom.v"
            path.write_bytes(b"\xef\xbb\xbfmodule bom(input x, output y); assign y = x; endmodule\n")
            result = compile_files(Path(temp))
            self.assertTrue(result.ok, result.output)

    def test_bom_error_reports_original_path(self):
        with tempfile.TemporaryDirectory(prefix="verylogiccheck_bom_err_") as temp:
            path = Path(temp) / "bad.v"
            path.write_bytes(b"\xef\xbb\xbfmodule bad(input clk);\nreg [31:0] pc\nalways @(posedge clk) pc <= pc + 1;\nendmodule\n")
            result = compile_files(Path(temp))
            self.assertFalse(result.ok)
            self.assertTrue(result.diagnostics)
            self.assertEqual(Path(result.diagnostics[0].file).resolve(), path.resolve())
            self.assertNotIn("verylogiccheck_src_", result.output)


class CliTests(unittest.TestCase):
    def test_json_output(self):
        completed = subprocess.run(
            [sys.executable, str(PROJECT_ROOT / "verylogiccheck.py"), str(PROJECT_ROOT / "examples" / "ok"), "--json"],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        data = json.loads(completed.stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["errors"], 0)

    def test_error_exit_code(self):
        completed = subprocess.run(
            [sys.executable, str(PROJECT_ROOT / "verylogiccheck.py"), str(PROJECT_ROOT / "examples" / "error")],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )
        self.assertEqual(completed.returncode, 1)
        self.assertIn("未通过", completed.stdout)


if __name__ == "__main__":
    unittest.main()
