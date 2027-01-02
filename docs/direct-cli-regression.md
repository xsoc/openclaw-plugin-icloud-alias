# Direct CLI test timing (#70)

The wrapper runs the whole Python suite, not one CLI invocation. On macOS,
Vitest's five-second budget included Python startup, generated cases and
time off CPU. A synchronous spawn also blocked Vitest's timer: it could
report a timeout after Python returned but could not stop a hung child.

## Evidence

- On fb93596 the same case took 11.721 s (timeout) and 4.397 s (pass).
  The first gate also failed OSV discovery, a separate check.
- On 1439dda the unmodified wrapper timed out at 19.732 s. A separate
  successful run of all 16 Python tests took 6.13 s elapsed (2.23 s user,
  0.16 s system); unittest measured 3.781 s inside the suite. Even a
  two-test probe took 30.96 s elapsed for 0.59 s CPU and 0.251 s inside
  unittest. Variation is not confined to the generated loops.
- Profiling the full suite showed 10,042 argparse parse_args calls.
  Generated input testing accounted for 5.088 of 8.348 profiled CPU
  seconds. Profiling adds overhead; these are not gate timings.

These samples show both real work and variable wall time outside test
execution. They cannot reconstruct the original scheduler or I/O history.
The async wrapper allows 120 s for the full child, with 10 s more for
Vitest to report termination. This is a hang guard, not a latency target.
Only this integration case changes its budget.

## Reproduce on macOS

Use synthetic fixtures only, with the same dependencies and system Python.
Prefix each timed command with `taskpolicy -c background nice -n 10`.

1. Run `/usr/bin/time -p /usr/bin/python3 -I -S -B -X utf8 tests/test_tool_inputs.py -v`.
   Compare elapsed, user and system times with unittest's own duration.
   For the short probe, replace `-v` with `AuthState`. For CPU profiling
   use the same interpreter flags with `-` instead of the script and
   supply this program on stdin:

   ```python
   import cProfile, pstats, sys, time, unittest
   sys.path.insert(0, "tests")
   import test_tool_inputs
   suite = unittest.defaultTestLoader.loadTestsFromModule(test_tool_inputs)
   profile = cProfile.Profile(time.process_time)
   result = profile.runcall(unittest.TextTestRunner().run, suite)
   pstats.Stats(profile).strip_dirs().sort_stats("cumulative").print_stats(42)
   sys.exit(not result.wasSuccessful())
   ```
2. Run `node_modules/.bin/vitest run src/tool-inputs.test.ts -t 'validates direct CLI' --reporter=verbose`
   once per probe. For a controlled delay, prepend a private directory to
   PATH for this command only. Put an executable named python3 there:

   ```sh
   #!/bin/sh
   sleep 6
   exec /usr/bin/python3 "$@"
   ```

   The delay alone exceeds the old budget. With the new wrapper the
   delayed run passed in 10.722 s, including all 16 tests (Python exit 0).
3. In separate probes replace the script body with `exit 7`,
   `echo unexpected` or `exec /bin/sleep 300`. All must fail: nonzero
   status, unexpected stdout, and child termination at the deadline.
   Record the shell PID before exec to check that sleep is gone.
4. Remove the PATH override. Run the full gate without a test filter:
   `OSV_OFFLINE=1 REQUIRE_PIN_VERIFY=1 taskpolicy -c background nice -n 10 tools/check_all.sh`.
