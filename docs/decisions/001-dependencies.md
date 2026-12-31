# 1. Keep the plugin's existing dependency pins

- **Status:** Retrospective record, 2027-01-01
- **Basis:** [PR #53](https://github.com/xsoc/openclaw-plugin-icloud-alias/pull/53)
  merged as [05301be](https://github.com/xsoc/openclaw-plugin-icloud-alias/commit/05301be758667123415b7d491fec0c937cbb2c27).
  This describes the current rationale, not an account of the original approval.

## Question

Should closing the documentation gap in #48 change the dependency set?

## Options

1. **Keep the pins.** Preserve the existing build and helper interfaces. The
   project still needs to track upstream changes and advisories.
2. **Replace or upgrade packages now.** This could reduce maintenance costs,
   but would require compatibility testing unrelated to the missing record.

Recommendation: keep the pins so the documentation matches the reviewed tree.

## Decision

Retain the versions in the manifests from PR #53:

- [package.json](../../package.json) uses TypeBox 1.4.12 to define tool input
  schemas. OpenClaw 2026.9.6 supplies the plugin SDK for development. The
  OpenClaw peer range describes compatible hosts, not the locked build version.
  TypeScript 7.0.2 compiles the plugin and Vitest 5.1.2 runs its contract tests.
- [requirements.txt](../../requirements.txt) pins pyicloud 2026.12.4 so the
  Python helper can use its Hide My Email client rather than implement the
  service protocol itself.
- [package-lock.json](../../package-lock.json) fixes the npm installation tree,
  including transitive packages and the resolutions selected by the manifest's
  overrides. Keep these together rather than update individual paths here.

## Consequences

[NOTICES.md](../../NOTICES.md) lists the Python pin and each locked npm path,
including development, optional and bundled packages, with version, licence
and source. This record does not change the inventory or runtime. Review
future additions separately and update the manifests, lockfile where applicable,
and notices together.
