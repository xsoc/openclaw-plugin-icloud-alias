"""Offline contract tests for the helper's command-line and stdin readers."""

from __future__ import annotations

import contextlib
import io
import sys
import unittest

sys.path.insert(0, "bin")
import icloud_hme as helper


class ToolInputs(unittest.TestCase):
    def setUp(self) -> None:
        # Keep the isolated interpreter's startup path free of asyncio and unittest.mock.
        for module, attr in (
            (helper, "get_api"),
            (helper.select, "select"),
            (sys, "argv"),
            (sys, "stdin"),
        ):
            self.addCleanup(setattr, module, attr, getattr(module, attr))
        helper.get_api = lambda: self.fail("account access")
        helper.select.select = lambda readers, *_: (readers, [], [])

    def test_reject_before_account_access(self) -> None:
        bad = [
            ["status", "--code", "12345"],
            ["list", "--code", "1234567"],
            ["create", "--code", "１２３４５６"],
            ["delete", "--alias", "id", "--code="],
            ["status", "--code", "123 456"],
            ["status", "--code", "123456\n"],
            ["create", "--label", "😀" * 129],
            ["create", "--note", " " * 1025],
            ["delete", "--alias", "x" * 321],
            ["delete", "--alias", " "],
            ["delete", "--alias", "a b"],
            ["delete", "--alias", "a@b@c"],
            ["delete", "--alias", "@b"],
            ["delete", "--alias", "a@"],
        ]
        bad.extend(["list", "--limit", v] for v in ("0", "-1", "1.5", "1001", "1_0", "1" * 5000))
        for args in bad:
            with self.subTest(command=args[0], option=args[1]):
                sys.argv = ["fixture", *args]
                with (
                    contextlib.redirect_stderr(io.StringIO()) as error,
                    self.assertRaises(SystemExit) as result,
                ):
                    helper.main()
                self.assertEqual(result.exception.code, 2)
                self.assertEqual(error.getvalue(), "Invalid iCloud helper arguments.\n")

    def test_valid_boundaries_and_defaults(self) -> None:
        parser = helper.build_parser()
        create = parser.parse_args(["create", "--label=" + "😀" * 128, "--note=" + "a" * 1024])
        self.assertEqual(create.label, "😀" * 128)
        self.assertEqual(create.note, "a" * 1024)
        self.assertEqual(parser.parse_args(["create"]).label, "OpenClaw")
        self.assertEqual(parser.parse_args(["create"]).note, "Created by OpenClaw")
        self.assertEqual(parser.parse_args(["create", "--label=-label"]).label, "-label")
        for alias in ("id" * 160, "a@example.invalid"):
            self.assertEqual(parser.parse_args(["delete", "--alias", alias]).alias, alias)
        for limit in (1, 1000):
            self.assertEqual(parser.parse_args(["list", "--limit", str(limit)]).limit, limit)
        self.assertIsNone(parser.parse_args(["list"]).limit)
        self.assertEqual(parser.parse_args(["status", "--code", "012345"]).code, "012345")

    def read_code(self, line: str) -> str | None:
        sys.stdin = io.StringIO(line)
        try:
            return helper.read_code_line()
        finally:
            self.assertLessEqual(sys.stdin.tell(), 7)

    def test_stdin(self) -> None:
        self.assertEqual(self.read_code("012345\n"), "012345")
        self.assertEqual(self.read_code(""), None)
        for line in ("12345\n", " 123456\n", "１２３４５６\n", "1" * 10000):
            with contextlib.redirect_stdout(io.StringIO()) as output, self.assertRaises(SystemExit):
                self.read_code(line)
            self.assertEqual(
                output.getvalue(), '{"status": "error", "error": "Invalid verificationCode."}\n'
            )

    def test_generated_inputs(self) -> None:
        parser = helper.build_parser()
        options = [
            ("status", "code"),
            ("create", "label"),
            ("create", "note"),
            ("delete", "alias"),
            ("list", "limit"),
        ]
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            for i in range(2000):
                pad = "😀" * (i % 128)
                malformed = (pad + "\0" + str(i), str(i) + "\ud800", "x" * (1025 + i))
                numbers = (str(i + 1001), str(-i), str(i) + ".5")
                for command, name in options:
                    cases = numbers if name == "limit" else malformed
                    value = cases[i % len(cases)]
                    with self.assertRaises(SystemExit):
                        parser.parse_args([command, f"--{name}={value}"])
                with self.assertRaises(SystemExit):
                    self.read_code(str(i) + pad + "x\n")


if __name__ == "__main__":
    unittest.main()
