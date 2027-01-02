"""Offline contract tests for helper inputs and authentication checks."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import unittest
from argparse import Namespace
from collections.abc import Callable, Iterator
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
        self.events: list[str] = []
        self.validated = False
        self.service_accessed = False

    def read_state(self, name: str) -> bool | None:
        self.events.append(name)
        state = next(self.states)
        if isinstance(state, Exception):
            raise state
        return state

    @property
    def requires_2fa(self) -> bool | None:
        return self.read_state("2fa")

    @property
    def requires_2sa(self) -> bool | None:
        return self.read_state("2sa")

    def validate_2fa_code(self, code: str) -> bool:
        self.events.append("validate")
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
            for stage, states, expected in (
                ("initial 2FA", (failure, False), ["2fa"]),
                ("legacy 2SA", (False, failure), ["2fa", "2sa"]),
                ("after code", (True, failure), ["2fa", "validate", "2fa"]),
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
                    self.assertEqual(account.events, expected)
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
                expected = ["2fa", "validate", "2fa"] if initial else ["2fa", "2sa"]
                account = FakeAccount(initial, False)
                self.assertIsNone(helper.ensure_authenticated(account, args))
                self.assertEqual(account.validated, initial)
                self.assertEqual(account.events, expected)
                pending_account = FakeAccount(initial, True)
                pending = helper.ensure_authenticated(pending_account, args)
                self.assertEqual(pending_account.events, expected)
                self.assertEqual(pending["status"], "2fa_failed" if initial else "error")


class CreateService:
    email = "alias@example.invalid"

    def __init__(self) -> None:
        self.reservation: object = {"anonymousId": "fixture", "private": "discard"}
        self.reserved: list[str] = []
        self.records: list[object] = [{"hme": "other@example.invalid"}]
        self.lookups = 0

    def generate(self) -> str:
        return self.email

    def reserve(self, address: str, label: str, note: str) -> object:
        self.reserved.append(address)
        return self.reservation

    def __iter__(self) -> Iterator[object]:
        self.lookups += 1
        for record in self.records:
            if isinstance(record, Exception):
                raise record
            yield record


class MutationCommand(unittest.TestCase):
    argv: list[str]

    def setUp(self) -> None:
        self.addCleanup(setattr, helper, "get_api", helper.get_api)
        self.args = helper.build_parser().parse_args(self.argv)

    def run_command(
        self,
        command: Callable[[Namespace], None],
        service: CreateService | DeleteService,
        error: bool,
    ) -> dict[str, object]:
        helper.get_api = lambda: SimpleNamespace(
            requires_2fa=False, requires_2sa=False, hidemyemail=service
        )
        with (
            contextlib.redirect_stdout(io.StringIO()) as out,
            contextlib.redirect_stderr(io.StringIO()) as err,
        ):
            if error:
                with self.assertRaises(SystemExit) as exit_status:
                    command(self.args)
                self.assertEqual(exit_status.exception.code, 1)
            else:
                command(self.args)
        self.assertEqual(err.getvalue(), "")
        return json.loads(out.getvalue())


class CreateLookup(MutationCommand):
    argv = ["create"]

    def create(self, service: CreateService, *, error: bool = False) -> dict[str, object]:
        result = self.run_command(helper.cmd_create, service, error)
        self.assertEqual(service.lookups, 0 if error else 1)
        return result

    def test_post_create_lookup(self) -> None:
        email = CreateService.email
        match = {"hme": email, "anonymousId": "fixture"}
        details = {
            **match,
            "label": "test",
            "note": "note",
            "isActive": True,
            "createTimestamp": 123,
        }
        for outcome, records, expected in (
            ("failure", [RuntimeError("private fixture")], None),
            ("no match", [], None),
            ("match", [match], match),
            ("details", [{**details, "private": ["discard"]}], details),
        ):
            with self.subTest(outcome=outcome):
                service = CreateService()
                service.records.extend(records)
                self.assertEqual(
                    self.create(service),
                    {
                        "status": "created",
                        "email": email,
                        "label": self.args.label,
                        "note": self.args.note,
                        "alias": expected,
                        "reservation": {"anonymousId": "fixture"},
                        **({"message": self.warning} if outcome == "failure" else {}),
                    },
                )
                self.assertEqual(service.reserved, [email])

    warning = "The address was reserved, but the alias details could not be retrieved."

    def test_unconfirmed_reservation(self) -> None:
        for payload in (
            None,
            False,
            True,
            [],
            {},
            {"error": "private"},
            {"anonymousId": "fixture", "success": False},
            {"anonymousId": "fixture", "error": "private"},
            {"anonymousId": ""},
            {"anonymousId": 1},
            {"anonymousId": " "},
            {"anonymousId": "x" * 321},
            {"anonymousId": "id", "hme": "other@example.invalid"},
        ):
            with self.subTest(payload=payload):
                self.check_unconfirmed(payload)

    def check_unconfirmed(self, payload: object) -> None:
        service = CreateService()
        service.reservation = payload
        self.assertEqual(
            self.create(service, error=True),
            {"status": "error", "error": "iCloud could not confirm the Hide My Email reservation."},
        )
        self.assertEqual(service.reserved, [service.email])

    def check_bad_lookup(self, record: object) -> None:
        service = CreateService()
        service.records.append(record)
        self.assertEqual(
            self.create(service),
            {
                "status": "created",
                "email": service.email,
                "label": self.args.label,
                "note": self.args.note,
                "alias": None,
                "reservation": {"anonymousId": "fixture"},
                "message": self.warning,
            },
        )
        self.assertEqual(service.reserved, [service.email])

    def test_invalid_lookup(self) -> None:
        match = {"hme": CreateService.email, "anonymousId": "fixture"}
        for record in (
            None,
            {},
            {"hme": []},
            {"hme": "not an address"},
            {**match, "anonymousId": "different"},
            {**match, "label": "x" * 129},
            {**match, "note": {}},
            {**match, "isActive": 1},
            {**match, "createdAt": -1},
            {**match, "createTimestamp": 2**53},
        ):
            with self.subTest(record=record):
                self.check_bad_lookup(record)

    def test_generated_results(self) -> None:
        for i in range(2000):
            invalid = ("x" * (321 + i), f"id{i}\x00", f"id{i}\ud800")[i % 3]
            self.check_unconfirmed({"anonymousId": invalid})
            self.check_bad_lookup(
                {"hme": CreateService.email, "anonymousId": "fixture", "label": invalid}
            )
            service = CreateService()
            service.email = invalid + "@example.invalid"
            self.assertEqual(self.create(service, error=True)["status"], "error")
            self.assertEqual(service.reserved, [])


class DeleteService(list[dict[str, object]]):
    email = "alias@example.invalid"

    def __init__(self, response: object) -> None:
        super().__init__([{"hme": self.email, "anonymousId": "fixture"}])
        self.response = response
        self.calls: list[str] = []

    def delete(self, ident: str) -> object:
        self.calls.append(ident)
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


class DeleteResult(MutationCommand):
    argv = ["delete", "--alias", "fixture"]

    def delete(self, service: DeleteService, *, error: bool = False) -> dict[str, object]:
        return self.run_command(helper.cmd_delete, service, error)

    def check_confirmed(self, payload: object, email: str | None) -> None:
        service = DeleteService(payload)
        self.assertEqual(
            self.delete(service),
            {
                "status": "deleted",
                "anonymousId": "fixture",
                "email": email,
                "result": {"anonymousId": "fixture"},
            },
        )
        self.assertEqual(service.calls, ["fixture"])

    def test_confirmed_delete(self) -> None:
        for alias, email in (("fixture", None), (DeleteService.email.upper(), DeleteService.email)):
            self.args.alias = alias
            self.check_confirmed({"anonymousId": "fixture", "private": "discard"}, email)

    def test_id_only_delete_result_fields(self) -> None:
        for field, invalid, valid in (
            ("hme", "missing-at", DeleteService.email),
            ("success", 1, True),
        ):
            with self.subTest(field=field):
                self.check_unconfirmed({"anonymousId": "fixture", field: invalid})
                self.check_confirmed({"anonymousId": "fixture", field: valid}, None)

    def check_unconfirmed(self, payload: object) -> None:
        service = DeleteService(payload)
        self.assertEqual(
            self.delete(service, error=True),
            {"status": "error", "error": "iCloud could not confirm the Hide My Email deletion."},
        )
        self.assertEqual(service.calls, ["fixture"])

    def test_unconfirmed_delete(self) -> None:
        self.args.alias = DeleteService.email
        for payload in (
            None,
            False,
            True,
            [],
            {},
            {"error": "private"},
            {"success": True},
            {"anonymousId": ""},
            {"anonymousId": 1},
            {"anonymousId": "other"},
            {"anonymousId": "fixture", "success": False},
            {"anonymousId": "fixture", "error": "private"},
            {"anonymousId": "fixture", "hme": "other@example.invalid"},
        ):
            with self.subTest(payload=payload):
                self.check_unconfirmed(payload)

    def test_delete_exception(self) -> None:
        service = DeleteService(ValueError("private"))
        self.assertEqual(
            self.delete(service, error=True),
            {"status": "error", "error": "Could not delete the Hide My Email alias."},
        )
        self.assertEqual(service.calls, ["fixture"])

    def test_invalid_lookup_id(self) -> None:
        self.args.alias = DeleteService.email
        for ident in (True, 1, [], " ", "bad@id", "x" * 321):
            service = DeleteService({"anonymousId": ident})
            service[0]["anonymousId"] = ident
            self.assertEqual(self.delete(service, error=True)["status"], "error")
            self.assertEqual(service.calls, [])

    def test_generated_delete_results(self) -> None:
        for i in range(2000):
            self.check_unconfirmed({"anonymousId": f"fixture{i}"})


class UnavailableAccount:
    requires_2fa = False
    requires_2sa = False

    def __init__(self, reason: str) -> None:
        self.reason = reason

    @property
    def hidemyemail(self) -> list[object]:
        raise RuntimeError(self.reason)


class StatusLookup(unittest.TestCase):
    def setUp(self) -> None:
        self.addCleanup(setattr, helper, "get_api", helper.get_api)
        self.args = helper.build_parser().parse_args(["status"])

    def test_ready_reports_alias_count(self) -> None:
        helper.get_api = lambda: SimpleNamespace(
            requires_2fa=False, requires_2sa=False, hidemyemail=[object(), object()]
        )
        with contextlib.redirect_stdout(io.StringIO()) as output:
            helper.cmd_status(self.args)
        self.assertEqual(json.loads(output.getvalue()), {"status": "ready", "aliasCount": 2})

    def test_service_lookup_errors(self) -> None:
        subscription = (
            "Hide My Email is not available for this Apple ID. It requires an iCloud+ subscription."
        )
        for reason, expected in (
            ("Not available", subscription),
            ("Not activated", subscription),
            ("private fixture", "Could not open the Hide My Email service."),
        ):
            with self.subTest(reason=reason):
                account = UnavailableAccount(reason)
                self.check_status_error(account, expected)

    def test_count_error(self) -> None:
        account = SimpleNamespace(requires_2fa=False, requires_2sa=False, hidemyemail=object())
        self.check_status_error(account, "Hide My Email is not available.")

    def check_status_error(self, account: object, expected: str) -> None:
        helper.get_api = lambda: account
        with (
            contextlib.redirect_stdout(io.StringIO()) as output,
            contextlib.redirect_stderr(io.StringIO()) as err,
            self.assertRaises(SystemExit) as result,
        ):
            helper.cmd_status(self.args)
        self.assertEqual(result.exception.code, 1)
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(json.loads(output.getvalue()), {"status": "error", "error": expected})


if __name__ == "__main__":
    unittest.main()
