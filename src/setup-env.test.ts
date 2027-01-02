import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, it } from "vitest";

it("keeps account settings out of venv and pip and restores them for the helper", () => {
  const sandbox = mkdtempSync(join(tmpdir(), "alias setup "));
  try {
    symlinkSync("/usr/bin/dirname", join(sandbox, "dirname"));
    const interpreter = join(sandbox, "python");
    writeFileSync(interpreter, `#!/bin/bash
set -eu
compgen -e > venv.names
/bin/mkdir -p "$4/bin"
/bin/cat > "$4/bin/pip" <<'PIP'
#!/bin/bash
compgen -e > pip.names
PIP
/bin/cat > "$4/bin/python" <<'HELPER'
#!/bin/bash
[[ $ICLOUD_APPLE_ID == fixture && $ICLOUD_PASSWORD == synthetic &&
   $ICLOUD_CHINA_MAINLAND == 1 && $OPENCLAW_ICLOUD_ALIAS_HOME == "$HOME/session" ]] || exit 1
echo helper
HELPER
/bin/chmod +x "$4/bin/pip" "$4/bin/python"
`, { mode: 0o700 });

    const run = spawnSync(join(process.cwd(), "bin/icloud-hme"), ["status"], {
      cwd: sandbox,
      encoding: "utf8",
      env: {
        PATH: sandbox,
        HOME: sandbox,
        OPENCLAW_GATEWAY_TOKEN: "ambient",
        PIP_INDEX_URL: "ambient",
        OPENCLAW_ICLOUD_ALIAS_PYTHON: interpreter,
        OPENCLAW_ICLOUD_ALIAS_VENV: join(sandbox, "venv"),
        OPENCLAW_ICLOUD_ALIAS_HOME: join(sandbox, "session"),
        ICLOUD_APPLE_ID: "fixture",
        ICLOUD_PASSWORD: "synthetic",
        ICLOUD_CHINA_MAINLAND: "1",
      },
    });
    expect(run.status).toBe(0);
    expect(run.stdout).toBe("helper\n");
    for (const stage of ["venv", "pip"]) {
      const names = readFileSync(join(sandbox, stage + ".names"), "utf8");
      expect(names).toMatch(/^PATH$/m);
      expect(names).not.toMatch(/^(ICLOUD_|OPENCLAW_|PIP_)/m);
    }
  } finally {
    rmSync(sandbox, { recursive: true, force: true });
  }
});
