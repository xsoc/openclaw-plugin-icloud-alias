#!/usr/bin/env python3
"""iCloud Hide My Email helper for the OpenClaw icloud-alias plugin.

Uses pyicloud's reverse-engineered Hide My Email service (not an Apple API).
Credentials come from the environment (ICLOUD_APPLE_ID / ICLOUD_PASSWORD).
Outputs a single JSON object on stdout.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import select
import sys
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

if TYPE_CHECKING:
    from pyicloud import PyiCloudService
    from pyicloud.services.hidemyemail import HideMyEmailService


# Packaged with the helper and imported by the tool schemas.
LIMITS: dict[str, int] = json.loads(
    Path(__file__).with_name("input-limits.json").read_text("utf-8")
)
CODE_DIGITS = LIMITS["codeDigits"]
MAX_SAFE_JS_INTEGER = (1 << 53) - 1
ALIAS_PART = r"[^\s@\x00-\x1f\x7f-\x9f\ud800-\udfff\ufeff]+"


class HelperParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        # argparse's default diagnostics can echo sensitive option values.
        self.exit(2, "Invalid iCloud helper arguments.\n")


def valid_code(value: str) -> bool:
    return len(value) == CODE_DIGITS and value.isascii() and value.isdecimal()


def parse_code(value: str) -> str:
    if not valid_code(value):
        raise argparse.ArgumentTypeError("Invalid verificationCode.")
    return value


def parse_text(value: str, *, field: str) -> str:
    if len(value) > LIMITS[field] or re.search(r"[\x00\ud800-\udfff]", value):
        raise argparse.ArgumentTypeError(f"Invalid {field}.")
    if field == "alias":
        value = value.strip(" ")
        if not re.fullmatch(rf"{ALIAS_PART}(?:@{ALIAS_PART})?", value):
            raise argparse.ArgumentTypeError("Invalid alias.")
    return value


def parse_limit(value: str) -> int:
    maximum = LIMITS["limit"]
    if len(value) > len(str(maximum)) or not value.isascii() or not value.isdecimal():
        raise argparse.ArgumentTypeError("Invalid limit.")
    limit = int(value)
    if not 1 <= limit <= maximum:
        raise argparse.ArgumentTypeError("Invalid limit.")
    return limit


def emit(obj: dict[str, object]) -> None:
    print(json.dumps(obj, ensure_ascii=False))


def fail(message: str) -> NoReturn:
    emit({"status": "error", "error": message})
    sys.exit(1)


def get_home() -> Path:
    return Path(
        os.environ.get(
            "OPENCLAW_ICLOUD_ALIAS_HOME", str(Path.home() / ".openclaw" / "icloud-alias")
        )
    )


def get_api() -> PyiCloudService:
    apple_id = (os.environ.get("ICLOUD_APPLE_ID") or "").strip()
    password = os.environ.get("ICLOUD_PASSWORD") or ""
    if not apple_id:
        fail(
            "iCloud is not configured. Set appleId and password in the icloud-alias plugin config."
        )
    try:
        from pyicloud import PyiCloudService
    except Exception:
        fail("pyicloud is not installed in the plugin venv.")
    home = get_home()
    cookies = home / "cookies"
    cookies.mkdir(parents=True, exist_ok=True)
    os.chmod(str(home), 0o700)
    for attempt in range(3):
        try:
            # An empty password (not None) skips keyring lookup and lets
            # pyicloud reuse a cached trusted session token when one exists.
            return PyiCloudService(
                apple_id,
                password,
                cookie_directory=str(cookies),
                china_mainland=os.environ.get("ICLOUD_CHINA_MAINLAND") == "1",
                # With no password, allow reuse of an untrusted cached session
                # token so the pending 2FA step can still be completed.
                pause_2fa=not password,
            )
        except Exception as exc:
            # Apple intermittently refuses the SRP sign-in init with -900007;
            # retrying a moment later usually succeeds.
            if password and "-900007" in str(exc) and attempt < 2:
                time.sleep(3 + attempt * 3)
                continue
            break
    if not password:
        fail(
            "The saved iCloud session is missing or expired and no password is stored. "
            "Add your password in the icloud-alias plugin config, then retry."
        )
    fail("iCloud sign-in failed.")


def read_code_line(timeout: float = 600) -> str | None:
    sys.stdout.flush()
    ready, _, _ = select.select([sys.stdin], [], [], timeout)
    if not ready:
        return None
    # Read one extra character so a long line cannot pass as a valid prefix.
    line = sys.stdin.readline(CODE_DIGITS + 1)
    if not line:
        return None
    code = line.removesuffix("\n")
    if not valid_code(code):
        fail("Invalid verificationCode.")
    return code


def read_auth_state(read: Callable[[], bool]) -> bool:
    try:
        state = read()
    except Exception:
        state = None
    if not isinstance(state, bool):
        fail("Could not determine iCloud authentication state.")
    return state


def ensure_authenticated(api: PyiCloudService, args: argparse.Namespace) -> dict[str, str] | None:
    """Returns a status dict if auth needs user action, else None.

    With --wait-code, holds this process (and the 2FA challenge) open, emits
    2fa_required, then reads the code from stdin and validates it in-process.
    """
    if not read_auth_state(lambda: api.requires_2fa):
        if read_auth_state(lambda: api.requires_2sa):
            return {
                "status": "error",
                "error": (
                    "This Apple ID uses legacy two-step authentication, which is not "
                    "supported. Enable two-factor authentication in Apple ID settings."
                ),
            }
        return None

    if args.wait_code and not args.code:
        if hasattr(api, "request_2fa_code"):
            try:
                requested = api.request_2fa_code()
            except Exception:
                fail("Could not request an Apple verification code.")
            if requested is False:
                return {
                    "status": "error",
                    "error": (
                        "This iCloud 2FA challenge requires a security key, which this plugin"
                        " does not support."
                    ),
                }
        payload = {
            "status": "2fa_required",
            "message": (
                "A verification code was requested. Ask the user for the 6-digit code"
                " shown on their trusted Apple device (or sent by SMS), then call "
                "again with verificationCode."
            ),
        }
        method = getattr(api, "two_factor_delivery_method", None)
        notice = getattr(api, "two_factor_delivery_notice", None)
        if method and method != "unknown":
            payload["deliveryMethod"] = method
        if notice:
            payload["notice"] = notice
        emit(payload)
        code = read_code_line()
        if not code:
            fail("Timed out waiting for the 2FA code. Retry to request a fresh code.")
    elif args.code:
        code = args.code
    else:
        return {
            "status": "2fa_required",
            "message": (
                "Apple requires two-factor authentication. Call again without a code "
                "so a fresh code can be requested."
            ),
        }

    try:
        valid = api.validate_2fa_code(code)
    except Exception:
        valid = False
    if not valid:
        return {
            "status": "invalid_code",
            "message": (
                "That verification code was not accepted. Retry without a code to "
                "request a fresh code."
            ),
        }
    if read_auth_state(lambda: api.requires_2fa):
        return {
            "status": "2fa_failed",
            "message": (
                "The code was accepted but the session is still untrusted. Retry to "
                "request a fresh code."
            ),
        }
    return None


def get_hme(api: PyiCloudService) -> HideMyEmailService:
    try:
        return api.hidemyemail
    except Exception as exc:
        msg = str(exc)
        if "not available" in msg.lower() or "not activated" in msg.lower():
            fail(
                "Hide My Email is not available for this Apple ID. It requires an "
                "iCloud+ subscription."
            )
        fail("Could not open the Hide My Email service.")


def cmd_status(args: argparse.Namespace) -> None:
    api = get_api()
    pending = ensure_authenticated(api, args)
    if pending:
        emit(pending)
        return
    try:
        svc = api.hidemyemail
        count = len(svc)
    except Exception:
        fail("Hide My Email is not available.")
    emit({"status": "ready", "aliasCount": count})


def cmd_list(args: argparse.Namespace) -> None:
    api = get_api()
    pending = ensure_authenticated(api, args)
    if pending:
        emit(pending)
        return
    svc = get_hme(api)
    try:
        aliases = list(svc)
    except Exception:
        fail("Could not list Hide My Email aliases.")
    if not args.include_inactive:
        aliases = [a for a in aliases if a.get("isActive", True)]
    if args.limit:
        aliases = aliases[: args.limit]
    emit({"status": "ok", "aliases": aliases})


def valid_address(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) <= LIMITS["alias"]
        and re.fullmatch(rf"{ALIAS_PART}@{ALIAS_PART}", value) is not None
    )


def valid_id(ident: object) -> bool:
    return (
        isinstance(ident, str)
        and len(ident) <= LIMITS["alias"]
        and re.fullmatch(ALIAS_PART, ident) is not None
    )


def confirmed_id(result: object, email: str | None) -> str | None:
    # pyicloud's CLI requires a nonempty anonymousId for both reserve and delete.
    if not isinstance(result, dict):
        return None
    if result.get("success", True) is not True or result.get("error") is not None:
        return None
    if "hme" in result:
        address = result["hme"]
        if not valid_address(address) or (email is not None and address != email):
            return None
    ident = result.get("anonymousId")
    return ident if valid_id(ident) else None


def lookup_created_alias(
    svc: HideMyEmailService, email: str, ident: str
) -> dict[str, object] | None:
    for item in svc:
        if not isinstance(item, dict) or not valid_address(item.get("hme")):
            raise ValueError("Invalid alias address")
        if item["hme"] != email:
            continue
        if item.get("anonymousId") != ident:
            raise ValueError("Inconsistent alias id")
        alias: dict[str, object] = {"hme": email, "anonymousId": ident}
        for field in ("label", "note"):
            value = item.get(field)
            if value is not None:
                if not isinstance(value, str):
                    raise ValueError("Invalid alias text")
                alias[field] = parse_text(value, field=field)
        active = item.get("isActive")
        if active is not None:
            if not isinstance(active, bool):
                raise ValueError("Invalid alias state")
            alias["isActive"] = active
        for field in ("createdAt", "createTimestamp"):
            timestamp = item.get(field)
            if timestamp is not None:
                if type(timestamp) is not int or not 0 <= timestamp <= MAX_SAFE_JS_INTEGER:
                    raise ValueError("Invalid alias timestamp")
                alias[field] = timestamp
        return alias
    return None


def cmd_create(args: argparse.Namespace) -> None:
    api = get_api()
    pending = ensure_authenticated(api, args)
    if pending:
        emit(pending)
        return
    svc = get_hme(api)
    try:
        email = svc.generate()
    except Exception:
        fail("iCloud could not generate a new Hide My Email address.")
    if not valid_address(email):
        fail("iCloud did not return a generated Hide My Email address.")
    label = (args.label or "OpenClaw").strip() or "OpenClaw"
    note = (args.note or "Created by OpenClaw").strip() or "Created by OpenClaw"
    try:
        reservation = svc.reserve(email, label, note)
    except Exception:
        fail("iCloud could not reserve the generated Hide My Email address.")
    ident = confirmed_id(reservation, email)
    if ident is None:
        fail("iCloud could not confirm the Hide My Email reservation.")
    result: dict[str, object] = {
        "status": "created",
        "email": email,
        "label": label,
        "note": note,
        "alias": None,
        "reservation": {"anonymousId": ident},
    }
    try:
        result["alias"] = lookup_created_alias(svc, email, ident)
    except Exception:
        result["message"] = (
            "The address was reserved, but the alias details could not be retrieved."
        )
    emit(result)


def cmd_delete(args: argparse.Namespace) -> None:
    api = get_api()
    pending = ensure_authenticated(api, args)
    if pending:
        emit(pending)
        return
    svc = get_hme(api)
    ident = args.alias
    anonymous_id = ident
    email = None
    if "@" in ident:
        email = ident.lower()
        found = None
        try:
            for item in svc:
                if (item.get("hme") or "").lower() == email:
                    found = item
                    break
        except Exception:
            fail("Could not list Hide My Email aliases.")
        if not found:
            fail("No matching Hide My Email alias found.")
        anonymous_id = found.get("anonymousId") or found.get("anonymous_id") or ""
        if not valid_id(anonymous_id):
            fail("iCloud did not report an id for the requested alias.")
    try:
        result = svc.delete(anonymous_id)
    except Exception:
        fail("Could not delete the Hide My Email alias.")
    if confirmed_id(result, email) != anonymous_id:
        fail("iCloud could not confirm the Hide My Email deletion.")
    emit(
        {
            "status": "deleted",
            "anonymousId": anonymous_id,
            "email": email,
            "result": {"anonymousId": anonymous_id},
        }
    )


def build_parser() -> argparse.ArgumentParser:
    parser = HelperParser(prog="icloud-hme")
    sub = parser.add_subparsers(dest="command", required=True)

    for name in ("status", "list", "create", "delete"):
        p = sub.add_parser(name)
        p.add_argument("--code", type=parse_code)
        p.add_argument("--wait-code", action="store_true")

    p_list = sub.choices["list"]
    p_list.add_argument("--limit", type=parse_limit)
    p_list.add_argument("--include-inactive", action="store_true")

    p_create = sub.choices["create"]
    p_create.add_argument("--label", type=partial(parse_text, field="label"), default="OpenClaw")
    p_create.add_argument(
        "--note", type=partial(parse_text, field="note"), default="Created by OpenClaw"
    )

    p_delete = sub.choices["delete"]
    p_delete.add_argument("--alias", type=partial(parse_text, field="alias"), required=True)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    if args.command == "status":
        cmd_status(args)
    elif args.command == "list":
        cmd_list(args)
    elif args.command == "create":
        cmd_create(args)
    elif args.command == "delete":
        cmd_delete(args)


if __name__ == "__main__":
    main()
