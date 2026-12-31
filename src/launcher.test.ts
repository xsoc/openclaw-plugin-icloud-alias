import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, realpathSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, it } from "vitest";

it("installs the reviewed pyicloud pin from the plugin requirements on fresh setup", () => {
  const plugin = realpathSync(process.cwd());
  const sandbox = mkdtempSync(join(tmpdir(), "fresh alias "));
  try {
    // Expose no real Python fallback. Fake venv creation records pip's argv
    // and replaces the helper interpreter with a no-op.
    symlinkSync("/usr/bin/dirname", join(sandbox, "dirname"));
    const python = join(sandbox, "python");
    writeFileSync(python, `#!/bin/bash
set -eu
/bin/mkdir -p "$4/bin"
printf '#!/bin/bash\\nexit 0\\n' > "$4/bin/python"
/bin/cat > "$4/bin/pip" <<'PIP'
#!/bin/bash
printf '%s\\0' "$@" >> pip.args
PIP
/bin/chmod +x "$4/bin/python" "$4/bin/pip"
`, { mode: 0o700 });

    const result = spawnSync("/bin/bash", [join(plugin, "bin/icloud-hme")], {
      cwd: sandbox,
      env: {
        PATH: sandbox,
        OPENCLAW_ICLOUD_ALIAS_PYTHON: python,
        OPENCLAW_ICLOUD_ALIAS_VENV: join(sandbox, "new venv"),
      },
      encoding: "utf8",
    });
    expect(result.status, result.stderr).toBe(0);
    const args = readFileSync(join(sandbox, "pip.args"), "utf8").split("\0");
    const requirements = join(plugin, "requirements.txt");
    expect(args).toEqual(["install", "--quiet", "--disable-pip-version-check", "--require-hashes", "--only-binary=:all:", "-r", requirements, ""]);
    const pins = readFileSync(requirements, "utf8").replace(/\\\n\s*/g, " ").trim().split("\n");
    expect(pins.filter(line => line.startsWith("pyicloud==")).map(line => line.split(" ")[0]))
      .toEqual(["pyicloud==2026.12.4"]);
    for (const pin of pins) {
      expect(pin).toMatch(/^[\w.-]+==[\w.]+(?: ; [^\n]+?)?(?: +--hash=sha256:[a-f0-9]{64})+$/);
    }
  } finally {
    rmSync(sandbox, { recursive: true, force: true });
  }
});
