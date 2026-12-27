## Read these first

These rules are shared by every project and pinned in `standards/`. Don't edit them here.
This public repository holds only the pin. Run `tools/check_all.sh --fetch` on the Mac first;
never commit anything under `standards/` but `VERSION`.

- [Development rules](standards/common/dev-rules.md)
- [Agent guidance](standards/common/agent-guidance.md)

@standards/common/dev-rules.md
@standards/common/agent-guidance.md

Reviewers and the judge also read `standards/common/rubric.md`,
`standards/common/security-rubric.md` and `docs/rubric-local.md`.

## Plugin

- Never request or store the Apple ID password. Do not initiate an iCloud sign-in.
  The existing session uses cookies at `~/.openclaw/icloud-alias/cookies`. Keep them
  out of tests, logs and the repository. Use synthetic fixtures, not live tool calls.
- The TypeScript entry point is `src/index.ts`. The Bash launcher `bin/icloud-hme`
  runs `bin/icloud_hme.py`. Build with `npm run build`; do not hand-edit `dist/`.
- Install dependencies with `npm ci --ignore-scripts`. Run `REQUIRE_PIN_VERIFY=1 tools/check_all.sh`
  on the Mac. Hosted Actions never fetch private standards. Keep logs under `Temp/`.
- Before pushing, check every outgoing commit using the public-repo pre-push hook
  or `standards/sync.sh --check-commits` as described in the shared README.
