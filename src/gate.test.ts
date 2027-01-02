import { spawnSync } from "node:child_process";
import { copyFileSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { afterEach, beforeEach, expect, it } from "vitest";

let root: string;
const commit = "a".repeat(40);

function fixture(name: string, body: string) {
  const file = join(root, name);
  mkdirSync(dirname(file), { recursive: true });
  writeFileSync(file, body, { mode: 0o700 });
}

beforeEach(() => {
  root = mkdtempSync(join(tmpdir(), "alias-gate-"));
  fixture("tools/check_all.sh", "");
  copyFileSync("tools/check_all.sh", join(root, "tools/check_all.sh"));
  fixture("standards/VERSION", `tag: v1.2.0\ncommit: ${commit}\n`);
  fixture("standards/sync.sh", "#!/bin/bash\nexit 0\n");
  fixture("standards/common/templates/issue.md", "");
  fixture("standards/common/tla/check_tla.sh", `#!/bin/bash
echo "tlc $1" >> calls
test "$FAIL" != tlc
`);
  fixture(".github/ISSUE_TEMPLATE/issue.md", "");
  fixture("standards/common/lint/lib.sh", `
MIN_SHELLCHECK=1 EXACT_BANDIT=1 MIN_GITLEAKS=1 MIN_OSV_SCANNER=1 EXACT_ZIZMOR=1
failed_steps=""
step() { shift; "$@" || failed_steps=failed; }
finish() { test -z "$failed_steps"; }
require_tooling_tools() { :; }
require_tool() { :; }
lint_tooling() { :; }
on_files() { :; }
project_files() { git ls-files; }
`);
  // Each executable mock used to start Bash and basename on every call (#57).
  // Bash functions also run inside the gate's command substitutions and subshells.
  const tools = ["git", "npm", "python3", "shfmt", "gitleaks", "osv-scanner", "zizmor"];
  const functions = tools.map((tool) => `${tool}() { mock ${tool} "$@"; }`);
  fixture("mocks.sh", `
unset BASH_ENV
mock() {
  local tool=$1 dir
  shift
  echo "$$" >> mock-pids
  echo "$tool $*" >> calls
  case "$tool $1" in
    "git -c") dir="\${!#}"; mkdir -p "$dir" || return 1
      printf '%s\\n' 'echo "sync $1" >> calls' 'test "$FAIL" != "$1"' > "$dir/sync.sh" ;;
    "git -C") echo "$REMOTE" ;;
    "git ls-files") [[ "$FAIL" != list ]] || return 1
      if [[ "$FAIL" == file ]]; then printf 'bad file\\0next\\0'; fi ;;
    "gitleaks dir") [[ "\${!#}" != "bad file" ]] || return 1 ;;
  esac
  test "$FAIL" != "$tool"
}
${functions.join("\n")}
export PATH=/usr/bin:/bin
`);
});

afterEach(() => rmSync(root, { recursive: true, force: true }));

function run(env: Record<string, string> = {}) {
  const result = spawnSync("/bin/bash", ["tools/check_all.sh"], {
    cwd: root,
    env: {
      // Only expose system utilities after the mock functions load.
      PATH: root,
      BASH_ENV: join(root, "mocks.sh"),
      TMPDIR: root,
      REQUIRE_PIN_VERIFY: "1",
      REMOTE: commit,
      FAIL: "",
      ...env,
    },
    encoding: "utf8",
  });
  const calls = readFileSync(join(root, "calls"), "utf8");
  return { status: result.status, calls, output: result.stdout + result.stderr };
}

it("accepts a clean run with an empty project list", () => {
  const { status, calls } = run();
  expect(status).toBe(0);
  const pids = readFileSync(join(root, "mock-pids"), "utf8").trim().split("\n");
  expect(new Set(pids).size).toBe(1);
  expect(calls).toContain("sync --verify");
  expect(calls).toContain("python3 standards/common/security/check_ignores.py");
  expect(calls).toContain("--download-offline-databases");
  expect(calls).not.toContain("zizmor ");
  expect(calls).toContain("npm run build");
});

it.each(["shfmt", "python3", "osv-scanner", "list", "file", "--verify"])(
  "fails on isolated failure: %s", (FAIL) => {
    const { status, calls } = run({ FAIL });
    expect(status).toBe(1);
    expect(calls).toContain("npm run build");
    if (FAIL === "file") expect(calls).toContain("-- next");
  },
);

it("propagates a workflow scan failure", () => {
  fixture(".github/workflows/example.yml", "");
  const { status, calls } = run({ FAIL: "zizmor" });
  expect(calls).toContain("zizmor --offline --quiet .github/workflows");
  expect(status).toBe(1);
});

it.each(["invalid", "b".repeat(40), ""])("rejects mismatched checkout %s", (REMOTE) => {
  const { status, calls } = run({ REMOTE });
  expect(status).toBe(1);
  expect(calls).not.toContain("sync --fetch");
});

it.each(["0", "1"])("never fetches on hosted CI (required=%s)", (required) => {
  fixture("calls", "");
  const { status, calls, output } = run({ GITHUB_ACTIONS: "true", REQUIRE_PIN_VERIFY: required });
  expect(status).toBe(Number(required));
  expect(output).toContain("skipped: standards are checked on the Mac");
  expect(calls).not.toContain("git ");
  if (required === "0") expect(calls).toContain("npm test");
});

it("propagates a model check failure", () => {
  const { status, calls } = run({ FAIL: "tlc" });
  expect(calls).toContain("tlc spec");
  expect(status).toBe(1);
});
