from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "lean_output.py"
spec = importlib.util.spec_from_file_location("lean_output", SCRIPT)
lean_output = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lean_output)


class CompressionTests(unittest.TestCase):
    def test_small_output_is_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = lean_output.output_view(b"hello\n", "log", "", 12_000, Path(tmp), 16_000)
            self.assertEqual(result, "hello\n")
            self.assertFalse((Path(tmp) / ".lean-dev").exists())

    def test_original_is_byte_preserving_and_local(self):
        data = ("first\n" + "ok\n" * 10_000 + "last\n").encode()
        with tempfile.TemporaryDirectory() as tmp:
            view = lean_output.output_view(data, "log", "", 2_000, Path(tmp), 100)
            artifact_id = next(line.split(": ", 1)[1] for line in view.splitlines() if line.startswith("Artifact: "))
            self.assertEqual(lean_output.retrieve_artifact(Path(tmp), artifact_id), data)
            self.assertIn("last", view)
            self.assertIn("Retrieve all:", view)

    def test_traceback_and_failure_are_retained(self):
        lines = ["normal output"] * 200
        lines[100:107] = [
            "FAILED tests/test_math.py::test_add",
            "Traceback (most recent call last):",
            '  File "tests/test_math.py", line 14, in test_add',
            "    assert add(1, 2) == 4",
            "E   AssertionError: assert 3 == 4",
            "ValueError: bad value",
            "2 failed, 8 passed",
        ]
        view = lean_output.compact_text("\n".join(lines), "log", "", 3_000)
        self.assertIn("FAILED tests/test_math.py::test_add", view)
        self.assertIn("AssertionError", view)
        self.assertIn("ValueError", view)
        self.assertIn("2 failed, 8 passed", view)

    def test_original_omission_ranges_are_correct(self):
        lines = [f"line {i}" for i in range(1, 1001)]
        lines[499] = "ERROR at line 500"
        view = lean_output.compact_text("\n".join(lines), "log", "", 3_000)
        self.assertIn("line 1", view)
        self.assertIn("ERROR at line 500", view)
        self.assertIn("line 1000", view)
        self.assertNotIn("line 250\n", view)
        self.assertRegex(view, r"omitted original lines \d+-\d+")

    def test_query_terms_must_all_match(self):
        text = "alpha only\n" + "padding\n" * 1000 + "alpha beta gamma\n"
        view = lean_output.compact_text(text, "log", '"alpha beta"', 3_000)
        self.assertIn("alpha beta gamma", view)

    def test_query_matches_survive_small_budget(self):
        text = "intro\n" * 3000 + "needle in long output\n"
        view = lean_output.compact_text(text, "log", "needle", 1_000)
        self.assertIn("needle in long output", view)

    def test_repeated_lines_are_collapsed_with_original_line_number(self):
        text = "\n".join(["same line"] * 100 + ["ERROR final"] + ["last line"] * 100)
        view = lean_output.compact_text(text, "log", "", 2_000)
        self.assertIn("repeated original lines 1-100, 100 times", view)
        self.assertIn("ERROR final", view)
        self.assertIn("last line", view)

    def test_json_query_returns_matching_branch_and_length(self):
        data = {"items": [{"name": "one", "value": 1}, {"name": "needle", "value": 2}]}
        view = lean_output.compact_text(json.dumps(data), "json", "needle", 3_000)
        self.assertIn("needle", view)
        self.assertIn("array_length", view)
        self.assertNotIn('"one"', view)

    def test_json_without_query_keeps_shape_not_full_array(self):
        data = {"items": list(range(100))}
        view = lean_output.compact_text(json.dumps(data), "json", "", 3_000)
        self.assertIn("array_length", view)
        self.assertIn("omitted_items", view)
        self.assertNotIn("99", view)

    def test_invalid_json_falls_back_to_text(self):
        text = '{"unterminated": ' + "x" * 5000
        view = lean_output.compact_text(text, "json", "", 3_000)
        self.assertIn("unterminated", view)

    def test_diff_does_not_use_log_error_filtering(self):
        lines = ["diff --git a/a.py b/a.py", "@@ -1,3 +1,3 @@"]
        lines.extend(f" line {i}" for i in range(500))
        view = lean_output.compact_text("\n".join(lines), "diff", "", 3_000)
        self.assertIn("diff --git", view)
        self.assertIn("line 499", view)
        self.assertIn("omitted original lines", view)

    def test_large_errors_are_not_dropped_for_boilerplate(self):
        text = "intro\n" * 1000 + "E   AssertionError: important\n" + "stack line\n" * 50
        view = lean_output.compact_text(text, "log", "", 1_000)
        self.assertIn("AssertionError: important", view)


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.data = "first\nsecond\nthird\n".encode()
        self.artifact_id, _ = lean_output.write_artifact(self.root, self.data)

    def tearDown(self):
        self.temp.cleanup()

    def test_inclusive_line_range(self):
        # Test the underlying path/range logic without replacing process stdout.
        text = lean_output.retrieve_artifact(self.root, self.artifact_id).decode()
        self.assertEqual("".join(text.splitlines(keepends=True)[1:3]), "second\nthird\n")

    def test_id_cannot_escape_artifact_directory(self):
        with self.assertRaises(ValueError):
            lean_output.retrieve_artifact(self.root, "../../secret")

    def test_unknown_id_does_not_read_arbitrary_path(self):
        with self.assertRaises(FileNotFoundError):
            lean_output.retrieve_artifact(self.root, "00000000-0000-0000-0000-000000000000")

    def test_symlink_artifact_is_rejected(self):
        outside = self.root / "outside.txt"
        outside.write_bytes(b"private")
        path = self.root / ".lean-dev" / "originals" / f"{self.artifact_id}.txt"
        path.unlink()
        try:
            path.symlink_to(outside)
        except OSError:
            self.skipTest("Symlinks are not available on this Windows account")
        with self.assertRaises(ValueError):
            lean_output.retrieve_artifact(self.root, self.artifact_id)


class CliTests(unittest.TestCase):
    def run_cli(self, *args, cwd=None):
        return subprocess.run(
            [sys.executable, "-I", str(SCRIPT), *map(str, args)],
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )

    def test_run_preserves_exit_code_and_stderr(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self.run_cli(
                "run", "--threshold", "20", "--max-chars", "2000", "--root", tmp,
                "--", sys.executable, "-c",
                "import sys; print('start'); print('ERROR fatal', file=sys.stderr); sys.exit(7)",
            )
            self.assertEqual(result.returncode, 7)
            self.assertIn(b"start", result.stdout)
            self.assertIn(b"ERROR fatal", result.stderr)

    def test_compress_and_retrieve_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = ("start\n" + "padding\n" * 3000 + "ERROR last\n").encode()
            source = root / "output.log"
            source.write_bytes(data)
            result = self.run_cli(
                "compress", "--file", source, "--threshold", "100", "--max-chars", "2000", "--root", root
            )
            self.assertEqual(result.returncode, 0, result.stderr.decode())
            marker = b"Artifact: "
            artifact_id = next(
                line[len(marker):].decode() for line in result.stdout.splitlines() if line.startswith(marker)
            )
            restored = self.run_cli("retrieve", "--id", artifact_id, "--root", root)
            self.assertEqual(restored.stdout, data)
            partial = self.run_cli("retrieve", "--id", artifact_id, "--root", root, "--start", "2", "--end", "3")
            self.assertEqual(partial.stdout, b"padding\npadding\n")

    def test_retrieve_rejects_half_range(self):
        result = self.run_cli("retrieve", "--id", "not-a-uuid", "--start", "1")
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"must be supplied together", result.stderr)

    def test_skill_has_minimal_frontmatter_and_no_forced_permissions(self):
        text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\n"))
        self.assertIn("name: token-ronin", text)
        self.assertIn("argument-hint:", text)
        self.assertNotIn("allowed-tools:", text)
        self.assertNotIn("hooks:", text)
        self.assertIn("$ARGUMENTS", text)


class ArtifactRetentionTests(unittest.TestCase):
    def test_prune_keeps_newest_within_limit(self):
        import os
        import time

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            os.environ["LEAN_DEV_MAX_ARTIFACTS"] = "3"
            try:
                ids = []
                for i in range(5):
                    artifact_id, _ = lean_output.write_artifact(root, f"data-{i}".encode())
                    ids.append(artifact_id)
                    time.sleep(0.01)
            finally:
                del os.environ["LEAN_DEV_MAX_ARTIFACTS"]
            remaining = sorted(p.stem for p in (root / ".lean-dev" / "originals").glob("*.txt"))
            self.assertEqual(remaining, sorted(ids[-3:]))


if __name__ == "__main__":
    unittest.main()
