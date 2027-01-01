"""Offline contract tests for the helper's command-line and stdin readers."""

import contextlib
import io
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, "bin")
import icloud_hme as helper


class ToolInputs(unittest.TestCase):
    def test_reject_before_account_access(self):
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
        with patch.object(helper, "get_api", side_effect=AssertionError("account access")):
            for args in bad:
                with (
                    self.subTest(command=args[0], option=args[1]),
                    patch.object(sys, "argv", ["fixture", *args]),
                    contextlib.redirect_stderr(io.StringIO()) as error,
                    self.assertRaises(SystemExit) as result,
                ):
                    helper.main()
                self.assertEqual(result.exception.code, 2)
                self.assertEqual(error.getvalue(), "Invalid iCloud helper arguments.\n")

    def test_valid_boundaries_and_defaults(self):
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

    def read_code(self, line):
        stream = io.StringIO(line)
        with (
            patch.object(sys, "stdin", stream),
            patch.object(helper.select, "select", return_value=([stream], [], [])),
        ):
            try:
                return helper.read_code_line()
            finally:
                self.assertLessEqual(stream.tell(), 8)

    def test_stdin(self):
        self.assertEqual(self.read_code("012345\n"), "012345")
        self.assertEqual(self.read_code(""), None)
        with patch.object(helper, "emit") as emit:
            for line in ("12345\n", " 123456\n", "１２３４５６\n", "1" * 10000):
                with self.assertRaises(SystemExit):
                    self.read_code(line)
                emit.assert_called_with({"status": "error", "error": "Invalid verificationCode."})

    def test_generated_inputs(self):
        parser = helper.build_parser()
        options = [
            ("status", "code"),
            ("create", "label"),
            ("create", "note"),
            ("delete", "alias"),
            ("list", "limit"),
        ]
        with contextlib.redirect_stderr(io.StringIO()), patch.object(helper, "emit"):
            for i in range(2000):
                pad = str(i) * (i % 300)
                for command, name in options:
                    value = str(i + 1001) if name == "limit" else pad + "\0" + str(i)
                    with self.assertRaises(SystemExit):
                        parser.parse_args([command, f"--{name}={value}"])
                with self.assertRaises(SystemExit):
                    self.read_code(pad + "x\n")


if __name__ == "__main__":
    unittest.main()
