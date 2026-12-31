# iCloud Private Email Alias (OpenClaw plugin)

Creates and lists iCloud+ **Hide My Email** aliases for your Apple ID, via [pyicloud](https://github.com/timpalpant/pyicloud)'s reverse-engineered Hide My Email service. This is not an official Apple API.

## Tools

- `icloud_alias_create` — generate + reserve a new private alias (optional label, note, 2FA code)
- `icloud_alias_list` — list aliases (read-only)
- `icloud_alias_status` — check sign-in / 2FA state (read-only)

## Setup

1. iCloud+ subscription with Hide My Email enabled, and two-factor authentication on the Apple ID.
2. Configure the plugin: `appleId` + `password` (Apple ID password).
3. First tool call will trigger Apple 2FA. The user enters the 6-digit code shown on their trusted device; call again with `verificationCode`. The trusted session is cached in `~/.openclaw/icloud-alias/cookies`.
4. Python 3.9+ is required. On first run the launcher creates a venv at `plugins/icloud-alias/.venv` and installs `pyicloud` and its dependencies from the hash-locked wheels in `requirements.txt`. Setup fails if a matching wheel is unavailable or its hash differs. Existing environments are not updated.

## Notes

- Apple may change these private endpoints at any time.
- Use at your own risk; generating aliases counts against your iCloud+ Hide My Email quota.
