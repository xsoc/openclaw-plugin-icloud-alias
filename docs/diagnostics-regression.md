# Reproducing the diagnostics timeout (#62)

Use the same Mac checkout and dependencies at base 4edbf78 and the PR head.
Run each command under `taskpolicy -c background nice -n 10`. Record both
full SHAs. Only use the synthetic Python case in `src/diagnostics.test.ts`.

1. **Profile startup separately.** Extract the literal Python program passed
   to spawnSync in that case. Run it with /usr/bin/python3 and the fixture's
   own flags, inserting `-X importtime` before `-c`. Expect exit 1 (the
   simulated failure). Compare import rows excluding the header, and inspect
   cumulative microseconds for unittest.mock. Nested rows overlap: do not
   add asyncio to its parent's total. Never enable profiling in Vitest:
   stderr must stay empty.
2. **Simulate slow imports.** For this probe only, prepend a directory with
   an executable named python3 to PATH. Forward the flags before `-c` to
   /usr/bin/python3 and prefix the literal program with this audit hook:

   ```python
   import sys, time
   start = time.monotonic()
   events = 0
   def slow_import(event, args):
       global events
       if event == 'import':
           events += 1
           remaining = start + events * 0.060 - time.monotonic()
           if remaining > 0:
               time.sleep(remaining)
   sys.addaudithook(slow_import)
   ```

   Run `node_modules/.bin/vitest run src/diagnostics.test.ts -t 'keeps Python validation'`
   once per revision. Record duration, failure reason and exit code. The
   cumulative 60 ms schedule models import latency without adding every
   timer overrun to the next wait. Audit events are not profile rows.
   Expect a five-second timeout before the change and a pass after it.
3. **Check normal operation.** Run the full gate on the head without either
   probe. The comparison tests sensitivity to import delays, not the exact
   scheduling history of the original failure.
