import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, readdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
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
    expect(args).toEqual(["install", "--quiet", "--disable-pip-version-check", "-r", requirements, ""]);
    expect(readFileSync(requirements, "utf8").trim()).toBe("pyicloud==2026.12.4");
  } finally {
    rmSync(sandbox, { recursive: true, force: true });
  }
});

it.each(["failure", "fallback", "existing", "pip failure"])(
  "cleans only newly created venvs without shared staging: %s",
  (scenario) => {
    const sandbox = mkdtempSync(join(tmpdir(), "alias cleanup "));
    const target = join(sandbox, "nested", "new venv");
    const executable = (name: string, body: string) =>
      writeFileSync(join(sandbox, name), "#!/bin/bash\nset -eu\n" + body, { mode: 0o700 });
    try {
      symlinkSync("/usr/bin/dirname", join(sandbox, "dirname"));
      // Record moves without letting the original launcher write outside the sandbox.
      executable("mv", 'echo "$2" > moved; exit 1');
      executable("broken", '/bin/mkdir -p "$4"; echo partial > "$4/partial"; exit 1');
      if (scenario === "existing") {
        mkdirSync(target, { recursive: true });
        writeFileSync(join(target, "keep"), "original");
      }
      if (scenario === "fallback" || scenario === "pip failure") {
        executable("python3", `
test ! -e "$4/partial"
/bin/mkdir -p "$4/bin"
echo '#!/bin/bash' > "$4/bin/python"
echo '#!/bin/bash' > "$4/bin/pip"
echo 'exit ${scenario === "pip failure" ? 1 : 0}' >> "$4/bin/pip"
/bin/chmod +x "$4/bin/python" "$4/bin/pip"
`);
      }

      const result = spawnSync("/bin/bash", [join(process.cwd(), "bin/icloud-hme")], {
        cwd: sandbox,
        env: { PATH: sandbox, OPENCLAW_ICLOUD_ALIAS_PYTHON: "broken", OPENCLAW_ICLOUD_ALIAS_VENV: target },
        encoding: "utf8",
      });
      expect(existsSync(join(sandbox, "moved"))).toBe(false);
      expect(result.status, result.stderr).toBe(scenario === "fallback" ? 0 : 1);
      if (scenario === "existing") {
        expect(readdirSync(target)).toEqual(["keep"]);
      } else {
        expect(existsSync(target)).toBe(scenario === "fallback");
      }
    } finally {
      rmSync(sandbox, { recursive: true, force: true });
    }
  },
);

it("keeps the new venv private at interpreter startup even with a permissive umask", () => {
  const sandbox = mkdtempSync(join(tmpdir(), "alias permissions "));
  try {
    symlinkSync("/usr/bin/dirname", join(sandbox, "dirname"));
    symlinkSync(process.execPath, join(sandbox, "node"));
    const python = join(sandbox, "python");
    writeFileSync(python, `#!/bin/bash
exec node -e '
  const fs = require("node:fs");
  const mode = fs.statSync(process.argv[1]).mode;
  fs.writeFileSync("target.mode", String(mode));
' "$4"
`, { mode: 0o700 });
    // The fake interpreter only records permissions; setup then cleans up the target.
    spawnSync("/bin/bash", ["-c", 'umask 000; exec /bin/bash "$1"', "test", join(process.cwd(), "bin/icloud-hme")], {
      cwd: sandbox,
      env: {
        PATH: sandbox,
        OPENCLAW_ICLOUD_ALIAS_PYTHON: python,
        OPENCLAW_ICLOUD_ALIAS_VENV: join(sandbox, "new venv"),
      },
    });
    const mode = Number(readFileSync(join(sandbox, "target.mode"), "utf8"));
    expect(mode & 0o077).toBe(0);
  } finally {
    rmSync(sandbox, { recursive: true, force: true });
  }
});
