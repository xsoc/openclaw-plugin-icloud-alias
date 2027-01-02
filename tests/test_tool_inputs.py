"""Offline contract tests for helper inputs and authentication checks."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import unittest
from collections.abc import Iterator
from types import SimpleNamespace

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


class FakeAccount:
    def __init__(self, *states: bool | None | Exception) -> None:
        self.states = iter(states)
        self.validated = False
        self.service_accessed = False

    def read_state(self) -> bool | None:
        state = next(self.states)
        if isinstance(state, Exception):
            raise state
        return state

    requires_2fa = property(read_state)
    requires_2sa = property(read_state)

    def validate_2fa_code(self, code: str) -> bool:
        self.validated = code == "012345"
        return self.validated

    @property
    def hidemyemail(self) -> list[object]:
        self.service_accessed = True
        return []


class AuthState(unittest.TestCase):
    def test_unreadable_state_stops_before_service_access(self) -> None:
        self.addCleanup(setattr, helper, "get_api", helper.get_api)
        args = helper.build_parser().parse_args(["status", "--code=012345"])
        for failure in (RuntimeError("private fixture"), None):
            for stage, states in (
                ("initial 2FA", (failure, False)),
                ("legacy 2SA", (False, failure)),
                ("after code", (True, failure)),
            ):
                with self.subTest(stage=stage, failure=type(failure).__name__):
                    account = FakeAccount(*states)
                    helper.get_api = lambda account=account: account
                    with (
                        contextlib.redirect_stdout(io.StringIO()) as output,
                        contextlib.redirect_stderr(io.StringIO()) as error,
                        self.assertRaises(SystemExit) as result,
                    ):
                        helper.cmd_status(args)
                    self.assertEqual(result.exception.code, 1)
                    self.assertFalse(account.service_accessed)
                    self.assertEqual(account.validated, stage == "after code")
                    self.assertEqual(error.getvalue(), "")
                    self.assertEqual(
                        output.getvalue(),
                        '{"status": "error", "error": '
                        '"Could not determine iCloud authentication state."}\n',
                    )

    def test_known_state(self) -> None:
        args = helper.build_parser().parse_args(["status", "--code=012345"])
        for initial in (False, True):
            with self.subTest(initial=initial):
                account = FakeAccount(initial, False)
                self.assertIsNone(helper.ensure_authenticated(account, args))
                self.assertEqual(account.validated, initial)
                pending = helper.ensure_authenticated(FakeAccount(initial, True), args)
                self.assertEqual(pending["status"], "2fa_failed" if initial else "error")


class CreateLookup(unittest.TestCase):
    def test_post_create_lookup(self) -> None:
        email = "alias@example.invalid"
        match = {"hme": email, "anonymousId": "fixture"}
        warning = "The address was reserved, but the alias details could not be retrieved."
        self.addCleanup(setattr, helper, "get_api", helper.get_api)
        args = helper.build_parser().parse_args(["create"])

        class Service:
            def __init__(self, outcome: str) -> None:
                self.outcome = outcome
                self.reserved: list[str] = []

            def generate(self) -> str:
                return email

            def reserve(self, address: str, label: str, note: str) -> bool:
                self.reserved.append(address)
                return True

            def __iter__(self) -> Iterator[dict[str, str]]:
                yield {"hme": "other@example.invalid"}
                if self.outcome == "failure":
                    raise RuntimeError("private fixture")
                if self.outcome == "match":
                    yield match

        for outcome in ("failure", "no match", "match"):
            with self.subTest(outcome=outcome):
                service = Service(outcome)
                account = SimpleNamespace(
                    requires_2fa=False, requires_2sa=False, hidemyemail=service
                )
                helper.get_api = lambda account=account: account
                with (
                    contextlib.redirect_stdout(io.StringIO()) as out,
                    contextlib.redirect_stderr(io.StringIO()) as err,
                ):
                    helper.cmd_create(args)
                self.assertEqual(err.getvalue(), "")
                self.assertEqual(service.reserved, [email])
                self.assertEqual(
                    json.loads(out.getvalue()),
                    {
                        "status": "created",
                        "email": email,
                        "label": args.label,
                        "note": args.note,
                        "alias": match if outcome == "match" else None,
                        "reservation": True,
                        **({"message": warning} if outcome == "failure" else {}),
                    },
                )


if __name__ == "__main__":
    unittest.main()
