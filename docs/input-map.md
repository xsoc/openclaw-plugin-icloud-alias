# Input map

Every outside input and its reader (security rule S2). This describes current
behaviour, not a guarantee of validation. “None” means no direct
test. Tests use synthetic fixtures, not iCloud. The tool and CLI checks below
share limits from `bin/input-limits.json`. “Boundary tests” refers to
`src/tool-inputs.test.ts` and `tests/test_tool_inputs.py`: schema, handler,
CLI and stdin cases plus 2,000 generated cases per validated field per
runtime and 2,000 stdin cases.

## Tool calls and plugin configuration

The tool names below omit the `icloud_alias_` prefix. On a new helper call,
`src/index.ts:startHelper` passes separate arguments without a shell. On a
live challenge, only the code goes to the existing process; it keeps its
original arguments. The Python readers below are in `bin/icloud_hme.py`.

| Input | Source | Reader (file:function) | Checks and failure handling | Tests / fuzz evidence |
| --- | --- | --- | --- | --- |
| `verificationCode` | All four tools | `src/index.ts:runHelper` | Optional; exactly six ASCII digits, no whitespace. Reject before spawning or consuming a challenge. Send only to a matching writable child, otherwise start a new call without the code. | Boundary tests; synthetic pending child |
| `label` | create | `src/index.ts:execute` → `parse_text`, `cmd_create` | Optional string, at most 128 code points before trimming. Reject NUL and unpaired surrogates. Blank defaults to `OpenClaw`. | Boundary tests |
| `note` | create | `src/index.ts:execute` → `parse_text`, `cmd_create` | Optional string, at most 1,024 code points before trimming. Same character checks as label. Blank defaults to `Created by OpenClaw`. | Boundary tests |
| `alias` | delete | `src/index.ts:execute` → `parse_text`, `cmd_delete` | Required string, at most 320 code points including outer spaces. Require a nonempty ID or two nonempty parts separated by one @; no internal whitespace, controls or unpaired surrogates. Look up emails case-insensitively. Confirmation remains descriptive only. | Boundary tests |
| `limit` | list | `src/index.ts:execute` → `parse_limit`, `cmd_list` | Optional integer 1–1,000. CLI requires at most four ASCII digits in range. Reject rather than clamp. Omitted means all; applied after loading and filtering. | Boundary tests |
| `includeInactive` | list | `src/index.ts:execute` → `bin/icloud_hme.py:cmd_list` | Optional boolean; truthy sets a flag. Otherwise filter on isActive (missing defaults to active); no handler type check. | None |
| `appleId` | OpenClaw config | `src/index.ts:runHelper`, `helperEnv` | Optional string in both schemas; falsy fails before spawn. Trim and lowercase for challenge key; pass original to child. No email or length validation. | None |
| `password` | OpenClaw config | `src/index.ts:helperEnv` | Optional string marked sensitive in `openclaw.plugin.json`; omitted becomes empty. No size check; session failure handled below. | None |
| `chinaMainland` | OpenClaw config | `src/index.ts:helperEnv` | Optional boolean; truthy maps to 1, otherwise 0. No independent type rejection. | None |

## Process and filesystem inputs

The plugin forwards only PATH, HOME and the three OPENCLAW_ICLOUD_ALIAS path
overrides below. It sets all three ICLOUD variables from config, never from
ambient account settings. Direct launcher calls supply their own environment.
The launcher unexports account settings and the session override until the
final Python exec. It passes only PATH to venv creation and pip installation.
See `src/diagnostics.test.ts` (spawn), `src/setup-env.test.ts` (setup environment)
and `src/launcher.test.ts` (launcher behavior).

| Input | Source | Reader (file:function) | Checks and failure handling | Tests / fuzz evidence |
| --- | --- | --- | --- | --- |
| PATH | Host process | `src/index.ts:helperEnv`, `bin/icloud-hme:make_venv` | Used for executable lookup; no trusted-path check. Missing Python candidates skipped; no usable candidate exits 1. | Spawn allowlist and setup environment; launcher: isolated PATH |
| `OPENCLAW_ICLOUD_ALIAS_PYTHON` | Environment | `bin/icloud-hme:make_venv` | Nonempty override tried first via command lookup; no trusted-path check. Requires successful venv creation and executable Python; tries fallbacks on failure. | Launcher: fake interpreter |
| `OPENCLAW_ICLOUD_ALIAS_VENV` and existing venv | Environment and local files | `bin/icloud-hme:top level`, `make_venv` | Defaults to plugin .venv. Trusts executable bin/python without confinement, ownership or package checks. Otherwise requires a newly created private directory; cleans failed attempts in place. | Launcher: fresh path with spaces, fallback, failure and existing directory |
| Requirements and packages | Plugin requirements.txt and pip sources | `bin/icloud-hme:top level` | Fresh setup runs pip with the pinned requirements file. Resolution delegated to pip without hash checks; install failure exits and removes the newly created venv. | Launcher: pin, pip argv and install failure |
| `ICLOUD_APPLE_ID` | Child environment | `bin/icloud_hme.py:get_api` | Strip; missing or blank fails. No format or length check. | None |
| `ICLOUD_PASSWORD` | Child environment | `bin/icloud_hme.py:get_api` | Missing or empty allows cached session reuse. No length check. Constructor failure without password reports missing or expired session. | None |
| `ICLOUD_CHINA_MAINLAND` | Child environment | `bin/icloud_hme.py:get_api` | Only literal 1 selects mainland endpoints; other values silently select default. | None |
| `OPENCLAW_ICLOUD_ALIAS_HOME`, HOME | Environment and OS home lookup | `bin/icloud_hme.py:get_home`, `get_api` | Defaults to ~/.openclaw/icloud-alias. No confinement or symlink check; creates cookies subdirectory and chmods home to 0700. Filesystem errors propagate. | None |
| Cached cookies and session data | Local cookies directory under selected home | `bin/icloud_hme.py:get_api` → PyiCloudService | Library reads cache; no plugin file size, ownership, path or schema validation. Constructor errors follow sign-in handling below. | None |
| Command and options | Spawn argv or direct CLI | `bin/icloud-hme:exec` → `bin/icloud_hme.py:main` | Quoted forwarding. argparse requires status, list, create or delete; rejects unknown options and missing required values with exit 2. Per-command values above. | None |
| `--code` and `--wait-code` | Helper CLI | `bin/icloud_hme.py:parse_code`, `ensure_authenticated` | A supplied code must be exactly six ASCII digits before account access. It takes precedence over waiting; otherwise wait selects stdin. Invalid CLI arguments exit 2 without echoing values. | Boundary tests |
| 2FA code line | Child stdin | `bin/icloud_hme.py:read_code_line` | Readiness timeout 600 seconds, not a completion deadline. Read at most seven characters including an optional newline. Require six ASCII digits before service validation. Timeout, EOF without a code and malformed lines fail. | Boundary tests; synthetic timeout in `src/diagnostics.test.ts` |
| JSON results | Helper stdout | `src/index.ts:startHelper`, `tryParse`, `failOnError`, `summarizeAlias` | Buffer UTF-8 lines without size cap; skip malformed JSON and nonobjects, accept arrays. First parsed object may open a challenge; missing final result fails. Error status throws; no full schema check. Non-array list becomes empty; nonobject aliases dropped or null. Created results retain only the exact lookup warning as a message. | Post-create test in `src/tool-inputs.test.ts` |
| Diagnostics and child termination | Helper stderr and process events | `src/index.ts:startHelper` | Ignores stderr. A synchronous spawn failure or a child error before the first result rejects with `Could not start iCloud helper.` On close, parse any remaining stdout; if there is still no result, reject with `iCloud helper failed.` Exit code not checked; no final response deadline. | `src/diagnostics.test.ts` |

## iCloud responses

pyicloud parses network data. The helper imposes no response size cap or
complete schema. Its `fail` emits an error object and exits 1; some errors
instead return status objects or propagate as exceptions.

| Input | Source | Reader (file:function) | Checks and failure handling | Tests / fuzz evidence |
| --- | --- | --- | --- | --- |
| Sign-in result | PyiCloudService | `bin/icloud_hme.py:get_api` | With password, retry exceptions containing -900007 up to twice. Otherwise fail on constructor exception; passwordless case above. | None |
| Authentication flags | iCloud via pyicloud | `bin/icloud_hme.py:ensure_authenticated` | Initial 2FA lookup exception fails; legacy two-step returns error. Exceptions reading legacy flag or rechecking trust after validation are treated as false. | None |
| Challenge and delivery metadata | iCloud via pyicloud | `bin/icloud_hme.py:ensure_authenticated` | Request exception fails; explicit false returns unsupported-key error. Truthy method other than unknown and truthy notice forwarded without type checks. | None |
| Code validation | iCloud via pyicloud | `bin/icloud_hme.py:ensure_authenticated` | Exception or falsy result returns invalid_code; still requiring 2FA returns 2fa_failed. | None |
| Service availability and count | Hide My Email | `bin/icloud_hme.py:get_hme`, `cmd_status` | Lookup or length errors fail; status uses direct lookup. No count bound. | None |
| Alias records | Hide My Email | `bin/icloud_hme.py:cmd_list`, `cmd_delete`, `cmd_create` | List materialization and delete lookup exceptions fail. Malformed records can raise during filtering. Create checks each address and projects only a matching address and confirmed ID, bounded label/note, boolean activity and nonnegative JS-safe integer timestamps. Invalid lookup data or exceptions preserve the reservation and add a fixed warning. A completed lookup with no match returns a null alias without a warning. | `CreateLookup` in `tests/test_tool_inputs.py` |
| Generated address | Hide My Email | `bin/icloud_hme.py:cmd_create` | Exceptions or invalid addresses fail before reserve. Require two nonempty alias parts separated by @ within the alias length bound. | `CreateLookup` |
| Reservation result | Hide My Email | `bin/icloud_hme.py:cmd_create` | Require a result object with a nonempty string `anonymousId` (pyicloud 2026.12.4, `cli/commands/hidemyemail.py:_require_mutation_result`). Check alias part syntax and length; any supplied `hme` must match. Reject a non-null `error` or a supplied `success` other than true. Emit only that ID from the reservation. Exceptions or unconfirmed results fail before lookup. | `CreateLookup` |
| Deletion result | Hide My Email | `bin/icloud_hme.py:cmd_delete` | Use the same result checks as reserve. Require the returned ID to match the requested or resolved ID; check any returned address against the requested email when known. Reject invalid resolved IDs before deletion. Exceptions and unconfirmed results fail; only the confirmed ID is retained from the result. | `DeleteResult` |

## Gate inputs

Gate inputs (security rule S2). Tests in `src/gate.test.ts` substitute local
commands and exercise the boundary without credentials or network access.

| Input | Source | Reader (file:function) | Checks and failure handling | Fuzzed by |
| --- | --- | --- | --- | --- |
| Standards release and checkout | Fixed GitHub HTTPS origin; tag and commit from `standards/VERSION` | `tools/check_all.sh:pinned_sync`, `standards_checks` | Require a numeric release tag and 40 lowercase hex digits. Shallow clone into a temporary directory; match both peeled tag and HEAD to the pin and reject a symlinked bootstrap before execution. Check the manifest and verify upstream. Any failure blocks the standards steps and fails the gate. Hosted Actions never fetch; a required skip fails. | Checkout mismatch cases (empty, malformed, wrong SHA), failed verification and hosted cases |
| Advisory database | OSV Scanner's upstream database or its local cache | `tools/check_all.sh:common_checks` | Check scanner version, use the scanner's database downloader and local vulnerability matching. Only explicit `OSV_OFFLINE=1` selects cached data without refresh. The scanner owns archive parsing and validation; any nonzero status, including download errors and findings, fails the gate. | Isolated OSV failure and clean download-flag case; database bytes are parsed by OSV, not the plugin |
| Project paths | Git index and unignored files | `tools/check_all.sh:scan_files` | Require successful enumeration before scanning. Read NUL-separated paths literally after the option terminator. Retain failures across later files and remove the temporary list on exit. | Empty list, enumeration error and spaced filename followed by a successful file |

## Manual verification of the runtime rows (#38)

Historical snapshot at #38; the rows above reflect subsequent changes. To repeat the comparison, start from the declarations and reads
below, match each input to a row above, then follow the reader through its
failure branches. Check test assertions separately from schema declarations.

| Source inspected | Comparison result |
| --- | --- |
| `openclaw.plugin.json` and `src/index.ts:227–325` | Both declare the same three config keys and four tools. The handlers take six distinct parameters: the shared code, two create fields, one delete field and two list fields. All have rows; the list handler clamps the limit but the CLI accepts negative integers. |
| `src/index.ts:34–46,60–148,163–209` and `bin/icloud-hme:5–31` | Matched environment allowlist, setup isolation, interpreter and venv selection, pip inputs and quoted argv. Traced stdout, stderr and close handling separately: invalid JSON is skipped, whereas closing without a parsed result rejects. |
| `bin/icloud_hme.py:34–97,319–347` | Matched home selection, cookie directory and sign-in variables, subcommands and flags. The cache is passed to the library, not validated locally. The stdin timeout covers readiness, not line length or completion. |
| `bin/icloud_hme.py:42–85,98–317` | Traced sign-in, challenge, validation, service lookup, count, record iteration, generation, reservation and deletion to the response rows. Invalid generated addresses fail; reserve and delete require a confirmed ID. |
| `src/index.test.ts`, `src/launcher.test.ts`, `src/gate.test.ts` | Assertions cover tool names, simulated fresh installation and gate inputs respectively. None exercises a live handler challenge, cached session or service response; no runtime fuzz harness was found. |
