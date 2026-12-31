import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

const manifest = JSON.parse(readFileSync("package.json", "utf8"));
const lock = JSON.parse(readFileSync("package-lock.json", "utf8"));

for (const group of ["dependencies", "devDependencies"]) {
  for (const [name, spec] of Object.entries(manifest[group])) {
    it(`pins ${group}.${name} to its resolved version`, () => {
      expect(spec).toBe(lock.packages[`node_modules/${name}`].version);
    });
  }
}
