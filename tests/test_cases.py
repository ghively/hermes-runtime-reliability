"""Every case: the reproducer catches the buggy version and the fixed version passes."""
import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from hrr import cases
from hrr.cli import main

ROOT = Path(__file__).resolve().parents[1]


class EveryCase(unittest.TestCase):
    def test_bug_reproduces(self):
        for case in cases.ALL:
            with self.subTest(case=case.number):
                self.assertFalse(case.check(case.buggy).passed, "reproducer no longer catches the bug")

    def test_fix_passes(self):
        for case in cases.ALL:
            with self.subTest(case=case.number):
                result = case.check(case.fixed)
                self.assertTrue(result.passed, result.evidence)

    def test_each_case_has_a_write_up_and_a_traceable_source(self):
        pins = json.loads((ROOT / "hrr" / "upstream_pins.json").read_text())
        for case in cases.ALL:
            with self.subTest(case=case.number):
                self.assertTrue((ROOT / case.doc).exists(), case.doc)
                # an upstream issue with pinned source lines, or the author's fork
                self.assertTrue(case.from_fork or case.issues)
                self.assertTrue(case.evidence)
                for ev in case.evidence:
                    self.assertIn(f"{ev.commit}:{ev.path}", pins)

    def test_cli_exit_code(self):
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(["--no-color"]), 0)
        self.assertIn(f"{len(cases.ALL)} of {len(cases.ALL)} cases", out.getvalue())

    def test_no_color_works_before_and_after_the_command(self):
        for argv in (["--no-color", "run", "2"], ["run", "2", "--no-color"]):
            with self.subTest(argv), redirect_stdout(io.StringIO()), mock.patch("hrr.cli.cmd_run", return_value=0) as run, \
                    mock.patch("sys.stdout.isatty", return_value=True, create=True):
                self.assertEqual(main(argv), 0)
                self.assertEqual(run.call_args.args, ([2], False))

    def test_cli_rejects_an_unknown_case_number_cleanly(self):
        from contextlib import redirect_stderr
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
            self.assertEqual(main(["run", "99"]), 2)
        self.assertIn("No case 99", err.getvalue())


if __name__ == "__main__":
    unittest.main()
