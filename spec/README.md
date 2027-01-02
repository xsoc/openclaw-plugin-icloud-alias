# Two-factor challenge model

Run `standards/common/tla/check_tla.sh spec` after `tools/check_all.sh --fetch`.
The local gate runs this check too. TLC explores two unique helper processes
and two command keys for one normalized account. Either process can start
first and both may choose the same command. The bound covers a retry or
overlap, not arbitrary numbers of helpers. No live service or code is used.

| Actions | Implementation boundary |
| --- | --- |
| Start, Restart | `runHelper` and `killPendingForAccount` in `src/index.ts`: a new call without a code or with no writable match discards registered challenges for the account. A gateway restart loses the whole in-memory map. A new request uses a fresh process, never the old code. |
| Request, Register | `ensure_authenticated` in `bin/icloud_hme.py` emits `2fa_required`. Node's `startHelper` handles the first line, then `runHelper` sets the map entry. A delayed notice can replace an entry or register an already closed process. |
| Submit, Receive, Timeout | Node removes the entry before writing; Python's `read_code_line` can time out or hit EOF before receiving input. The timer is an event, not a wall-clock simulation. |
| Validate, CheckTrust | `validate_2fa_code` false or throwing gives `invalid_code`. After a valid code, a true `requires_2fa` gives `2fa_failed`; false or an exception allows the command to proceed. `accepted` means that control path, not proof of trust or command success. |
| Exit, Collect | Child failure or close without a result is abstracted as exit. The final promise carries the result or fails the call. Replies record the challenge outcome, not the command payload or public error text. |

The model begins with calls requiring a challenge, not already signed-in
commands or the standalone CLI. It abstracts writable checks as observed
liveness; a lost write can end in timeout or exit. Restart models loss of
access, not guaranteed OS process termination. Once both helpers finish,
the model can idle.

The invariants check command ownership, single consumption, submission
before validation and correlation of replies with the originating helper.
They do not require immediate stale-entry cleanup (#9), rejection of
unmatched codes (#10), bounded completion after submission (#11) or
preservation of other pending commands (#12). For example, after Request
and Register, Timeout can leave a stale entry, and Start for another
command can interrupt a waiting helper. These are safety checks, not a
claim that the helper or network will always respond.
