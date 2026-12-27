# Local rubric notes

How rules from `standards/common/rubric.md` are scored in this project. This file may narrow how a
rule is scored. It never adds, drops or weakens a rule; changes to rules go to the shared standards.

- TypeScript: compare the registered tool names and input schemas with
  `openclaw.plugin.json`. Use Vitest for contract tests and `npm run build` for
  compiler evidence. Metadata checks alone do not exercise handlers.
- Node and Python: for helper changes, exercise success, malformed output,
  process failure and timeout with a fake child. Check argument boundaries,
  child cleanup and that diagnostics expose no credentials or session data.
- Packaging: check generated JavaScript against the TypeScript source and
  verify that neither local session state nor the fetched standards ship.
