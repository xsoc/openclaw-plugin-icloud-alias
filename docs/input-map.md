# Input map

Gate inputs (security rule S2). Tests in `src/gate.test.ts` substitute local
commands and exercise the boundary without credentials or network access.

| Input | Source | Reader (file:function) | Checks and failure handling | Fuzzed by |
| --- | --- | --- | --- | --- |
| Standards release and checkout | Fixed GitHub HTTPS origin; tag and commit from `standards/VERSION` | `tools/check_all.sh:pinned_sync`, `standards_checks` | Require a numeric release tag and 40 lowercase hex digits. Shallow clone into a temporary directory; match both peeled tag and HEAD to the pin and reject a symlinked bootstrap before execution. Check the manifest and verify upstream. Any failure blocks the standards steps and fails the gate. Hosted Actions never fetch; a required skip fails. | Checkout mismatch cases (empty, malformed, wrong SHA), failed verification and hosted cases |
| Advisory database | OSV Scanner's upstream database or its local cache | `tools/check_all.sh:common_checks` | Check scanner version, use the scanner's database downloader and local vulnerability matching. Only explicit `OSV_OFFLINE=1` selects cached data without refresh. The scanner owns archive parsing and validation; any nonzero status, including download errors and findings, fails the gate. | Isolated OSV failure and clean download-flag case; database bytes are parsed by OSV, not the plugin |
| Project paths | Git index and unignored files | `tools/check_all.sh:scan_files` | Require successful enumeration before scanning. Read NUL-separated paths literally after the option terminator. Retain failures across later files and remove the temporary list on exit. | Empty list, enumeration error and spaced filename followed by a successful file |
