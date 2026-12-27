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
import select
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

if TYPE_CHECKING:
    from pyicloud import PyiCloudService
    from pyicloud.services.hidemyemail import HideMyEmailService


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
    except Exception as exc:  # noqa: BLE001
        fail(f"pyicloud is not installed in the plugin venv: {exc}")
    home = get_home()
    cookies = home / "cookies"
    cookies.mkdir(parents=True, exist_ok=True)
    os.chmod(str(home), 0o700)
    last_exc = None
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
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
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
    fail(f"iCloud sign-in failed: {last_exc}")


def read_code_line(timeout: float = 600) -> str | None:
    sys.stdout.flush()
    ready, _, _ = select.select([sys.stdin], [], [], timeout)
    if not ready:
        return None
    line = sys.stdin.readline()
    if not line:
        return None
    return line.strip()


def ensure_authenticated(api: PyiCloudService, args: argparse.Namespace) -> dict[str, str] | None:
    """Returns a status dict if auth needs user action, else None.

    With --wait-code, holds this process (and the 2FA challenge) open, emits
    2fa_required, then reads the code from stdin and validates it in-process.
    """
    try:
        needs_2fa = api.requires_2fa
    except Exception as exc:  # noqa: BLE001
        fail(f"Could not determine iCloud authentication state: {exc}")

    if not needs_2fa:
        try:
            needs_2sa = api.requires_2sa
        except Exception:  # noqa: BLE001
            needs_2sa = False
        if needs_2sa:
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
            except Exception as exc:  # noqa: BLE001
                fail(f"Could not request an Apple verification code: {exc}")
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
        code = args.code.strip()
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
    except Exception as exc:  # noqa: BLE001
        return {
            "status": "invalid_code",
            "message": (
                "That code was not accepted (it may have expired or the challenge was"
                " already used). Retry without a code to request a fresh one. Detail:"
                f" {exc}"
            ),
        }
    if not valid:
        return {
            "status": "invalid_code",
            "message": (
                "That verification code was not accepted. Retry without a code to "
                "request a fresh code."
            ),
        }
    try:
        still_untrusted = api.requires_2fa
    except Exception:  # noqa: BLE001
        still_untrusted = False
    if still_untrusted:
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
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)
        if "not available" in msg.lower() or "not activated" in msg.lower():
            fail(
                "Hide My Email is not available for this Apple ID. It requires an "
                "iCloud+ subscription."
            )
        fail(f"Could not open the Hide My Email service: {exc}")


def cmd_status(args: argparse.Namespace) -> None:
    api = get_api()
    pending = ensure_authenticated(api, args)
    if pending:
        emit(pending)
        return
    try:
        svc = api.hidemyemail
        count = len(svc)
    except Exception as exc:  # noqa: BLE001
        fail(f"Hide My Email is not available: {exc}")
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
    except Exception as exc:  # noqa: BLE001
        fail(f"Could not list Hide My Email aliases: {exc}")
    if not args.include_inactive:
        aliases = [a for a in aliases if a.get("isActive", True)]
    if args.limit:
        aliases = aliases[: args.limit]
    emit({"status": "ok", "aliases": aliases})


def cmd_create(args: argparse.Namespace) -> None:
    api = get_api()
    pending = ensure_authenticated(api, args)
    if pending:
        emit(pending)
        return
    svc = get_hme(api)
    try:
        email = svc.generate()
    except Exception as exc:  # noqa: BLE001
        fail(f"iCloud could not generate a new Hide My Email address: {exc}")
    if not email:
        fail("iCloud did not return a generated Hide My Email address.")
    label = (args.label or "OpenClaw").strip() or "OpenClaw"
    note = (args.note or "Created by OpenClaw").strip() or "Created by OpenClaw"
    try:
        reservation = svc.reserve(email, label, note)
    except Exception as exc:  # noqa: BLE001
        fail(f"iCloud generated {email} but could not reserve it: {exc}")
    alias = None
    try:
        for item in svc:
            if item.get("hme") == email:
                alias = item
                break
    except Exception:  # noqa: BLE001
        pass
    emit(
        {
            "status": "created",
            "email": email,
            "label": label,
            "note": note,
            "alias": alias,
            "reservation": reservation,
        }
    )


def cmd_delete(args: argparse.Namespace) -> None:
    api = get_api()
    pending = ensure_authenticated(api, args)
    if pending:
        emit(pending)
        return
    svc = get_hme(api)
    ident = (args.alias or "").strip()
    if not ident:
        fail("Provide an alias email or anonymousId to delete.")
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
        except Exception as exc:  # noqa: BLE001
            fail(f"Could not list Hide My Email aliases: {exc}")
        if not found:
            fail(f"No Hide My Email alias found for {ident}.")
        anonymous_id = found.get("anonymousId") or found.get("anonymous_id") or ""
        if not anonymous_id:
            fail(f"iCloud did not report an id for {ident}.")
    try:
        result = svc.delete(anonymous_id)
    except Exception as exc:  # noqa: BLE001
        fail(f"Could not delete the Hide My Email alias: {exc}")
    emit({"status": "deleted", "anonymousId": anonymous_id, "email": email, "result": result})


def main() -> None:
    parser = argparse.ArgumentParser(prog="icloud-hme")
    sub = parser.add_subparsers(dest="command", required=True)

    for name in ("status", "list", "create", "delete"):
        p = sub.add_parser(name)
        p.add_argument("--code", default="")
        p.add_argument("--wait-code", action="store_true")

    p_list = sub.choices["list"]
    p_list.add_argument("--limit", type=int, default=0)
    p_list.add_argument("--include-inactive", action="store_true")

    p_create = sub.choices["create"]
    p_create.add_argument("--label", default="OpenClaw")
    p_create.add_argument("--note", default="Created by OpenClaw")

    p_delete = sub.choices["delete"]
    p_delete.add_argument("--alias", required=True)

    args = parser.parse_args()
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
