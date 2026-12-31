# Reproducing the gate shell regression (#57)

Use the same Mac, dependencies and unchanged `tools/check_all.sh` for both
revisions. Record both full SHAs in the PR check, and run the following
synthetic checks under `taskpolicy -c background nice -n 10`.

## Where the time goes

For each revision, use the setup, run and teardown from `src/gate.test.ts`
with a fresh fixture for each input: `FAIL=python3`, `FAIL=osv-scanner`,
and `REMOTE` set to 40 lowercase b characters. Measure elapsed time around
the synchronous shell invocation. Expect status 1 in all six cases.

For a diagnostic trace, run the same shell with `-x` and timestamp stderr
lines with a monotonic clock. On the base, sum the intervals from each
mock command to the next trace line. These intervals include scheduling
and mock work, not just process startup. Each executable mock launches
Bash and calls external `basename`. On the fix, the same commands enter
shell functions, so the next trace line is *inside* the mock. Compare
whole-run times across revisions, not those unequal trace intervals.
Timings are observations, not pass limits.

## Regression independent of machine speed

In a temporary copy of the base test, insert this one line immediately
after `tool=$(basename "$0")` in the executable mock:

```bash
echo "$$" >> mock-pids
```

Copy the fixed test's two lines from `const pids =` through the
`new Set(pids)` assertion immediately after the clean-run status check.
Make no other edits. Run the clean-run case with Vitest on this copy and
then on the unmodified head. Both must reach the assertion with status 0.
The base should fail on multiple distinct identities, not a missing file.
The fix should pass with one: Bash preserves `$$` in subshells, but each
new Bash executable has its own identity. This does not count all child
processes or assert that the gate avoids subshells.
