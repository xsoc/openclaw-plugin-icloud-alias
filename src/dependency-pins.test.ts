import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

const groups = ["dependencies", "devDependencies"] as const;
type Manifest = Record<(typeof groups)[number], Record<string, string>>;
type Lockfile = { packages: Record<string, { version: string }> };

const manifest: Manifest = JSON.parse(readFileSync("package.json", "utf8"));
const lock: Lockfile = JSON.parse(readFileSync("package-lock.json", "utf8"));

for (const group of groups) {
  for (const [name, spec] of Object.entries(manifest[group])) {
    it(`pins ${group}.${name} to its resolved version`, () => {
      expect(spec).toBe(lock.packages[`node_modules/${name}`].version);
    });
  }
}
