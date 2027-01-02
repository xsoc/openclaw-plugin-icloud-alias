import { execFile, spawn } from "node:child_process";
import { EventEmitter } from "node:events";
import { PassThrough } from "node:stream";
import { promisify } from "node:util";
import { Check } from "typebox/value";
import type { TSchema } from "typebox";
import { beforeEach, expect, it, vi } from "vitest";
import entry from "./index.js";

vi.mock("node:child_process", async (original) => ({
  ...await original<typeof import("node:child_process")>(),
  spawn: vi.fn(),
}));

type Tool = {
  name: string;
  parameters: TSchema;
  execute: (params: object, config: object) => Promise<unknown>;
};
vi.mock("openclaw/plugin-sdk/tool-plugin", () => ({
  defineToolPlugin: (plugin: { tools: (identity: (tool: Tool) => Tool) => Tool[] }) =>
    plugin.tools((tool) => tool),
}));

const tools = Object.fromEntries((entry as unknown as Tool[]).map((t) => [t.name.slice("icloud_alias_".length), t]));
const config = { appleId: "fixture" };
beforeEach(() => {
  vi.mocked(spawn).mockReset();
});

function fakeChild() {
  const child = Object.assign(new EventEmitter(), {
    stdin: new PassThrough(), stdout: new PassThrough(), exitCode: null,
  });
  vi.mocked(spawn).mockReturnValueOnce(child as unknown as ReturnType<typeof spawn>);
  return child;
}

const invalid = [
  ...Object.keys(tools).map((command) => ({
    command, field: "verificationCode",
    values: ["", " 123456", "123 456", "123456\n", "12345", "1234567", "12345a", "１２３４５６", 123456],
  })),
  { command: "create", field: "label", values: ["a".repeat(129), "bad\0label", "\ud800", false] },
  { command: "create", field: "note", values: [" ".repeat(1025), "bad\0note", 0] },
  { command: "delete", field: "alias", values: [undefined, "", " ", "a".repeat(321), "x\0", "a b", "a@", "@b", "a@b@c"] },
  { command: "list", field: "limit", values: [0, -1, 1.5, 1001, "10", NaN, Infinity, true] },
];

it.each(invalid)("rejects invalid $field on $command in the schema and before spawn", async ({ command, field, values }) => {
  const tool = tools[command];
  for (const value of [...values, null, {}, []]) {
    const args = { ...(command === "delete" ? { alias: "fixture-id" } : {}), [field]: value };
    expect(Check(tool.parameters, args)).toBe(false);
    await expect(tool.execute(args, config)).rejects.toEqual(new Error("Invalid " + field + "."));
  }
  expect(spawn).not.toHaveBeenCalled();
});

it.each([
  { command: "create", params: {}, args: [] },
  { command: "create", params: { label: "-label", note: "two words" }, args: ["--label=-label", "--note=two words"] },
  { command: "create", params: { label: "😀".repeat(128), note: "a".repeat(1024) },
    args: ["--label=" + "😀".repeat(128), "--note=" + "a".repeat(1024)] },
  { command: "delete", params: { alias: "a".repeat(320) }, args: ["--alias=" + "a".repeat(320)] },
  { command: "delete", params: { alias: "a@example.invalid" }, args: ["--alias=a@example.invalid"] },
  { command: "list", params: {}, args: [] },
  { command: "list", params: { limit: 1 }, args: ["--limit", "1"] },
  { command: "list", params: { limit: 1000 }, args: ["--limit", "1000"] },
])("forwards valid $command arguments separately", async ({ command, params, args }) => {
  const child = fakeChild();
  const tool = tools[command];
  expect(Check(tool.parameters, params)).toBe(true);
  const result = tool.execute(params, config);
  child.stdout.end('{"status":"ok"}\n');
  child.emit("close", 0);
  await expect(result).resolves.toMatchObject({ status: "ok" });
  expect(spawn).toHaveBeenCalledWith(expect.any(String), [command, ...args, "--wait-code"], expect.anything());
});

it("reports only the fixed post-create lookup warning and preserves the reserved address", async () => {
  const warning = "The address was reserved, but the alias details could not be retrieved.";
  const created = { status: "created", email: "alias@example.invalid", label: "fixture", note: "", alias: null };
  for (const message of [warning, undefined, "private fixture"]) {
    const child = fakeChild();
    const result = tools.create.execute({}, config);
    child.stdout.end(JSON.stringify({ ...created, message }) + "\n");
    child.emit("close", 0);
    await expect(result).resolves.toStrictEqual(message === warning ? { ...created, message: warning } : created);
  }
});

it("rejects invalid retries without writing to or consuming the live challenge", async () => {
  const child = fakeChild();
  const call = (args: object) => tools.create.execute(args, config);
  const first = call({});
  child.stdout.write('{"status":"2fa_required"}\n');
  await first;
  await expect(call({ verificationCode: "123 456" })).rejects.toThrow(/^Invalid verificationCode\./);
  await expect(call({ verificationCode: "012345", label: "x".repeat(129) })).rejects.toThrow(/^Invalid label\./);
  expect(child.stdin.read()).toBeNull();
  expect(child.stdin.writableEnded).toBe(false);
  const done = call({ verificationCode: "012345" });
  expect(child.stdin.read().toString()).toBe("012345\n");
  expect(spawn).toHaveBeenCalledTimes(1);
  child.stdout.end('{"status":"created"}\n');
  child.emit("close", 0);
  await expect(done).resolves.toMatchObject({ status: "created" });
});

const fuzzCases = 2000;
it.each([
  { command: "create", field: "label", max: 128 },
  { command: "create", field: "note", max: 1024 },
  { command: "delete", field: "alias", max: 320 },
  { command: "status", field: "verificationCode", max: 6 },
  { command: "list", field: "limit", max: 1000 },
])("checks 2,000 generated $field inputs before starting the helper", async ({ command, field, max }) => {
  for (let i = 0; i < fuzzCases; i++) {
    const pad = "😀".repeat(i % max);
    const malformed = [pad + "\0" + i, i + pad + "\ud800", "x".repeat(max + i + 1), { value: i }];
    const numbers = [-i, i + max, i + 0.5, String(i)];
    const cases = field === "limit" ? numbers : malformed;
    const value = cases[i % cases.length];
    await expect(tools[command].execute({ [field]: value }, config)).rejects.toThrow(/^Invalid /);
  }
  expect(spawn).not.toHaveBeenCalled();
});

// This case runs the entire Python suite, including generated cases. Give the
// child its own deadline so a hang is terminated before Vitest times out.
const pythonDeadlineMs = 120_000;
const reportingAllowanceMs = 10_000;

it("validates direct CLI options and bounded stdin with no service or session", async () => {
  const { stdout } = await promisify(execFile)("python3", [
    "-I", "-S", "-B", "-X", "utf8", "tests/test_tool_inputs.py",
  ], {
    encoding: "utf8", env: { PATH: process.env.PATH },
    timeout: pythonDeadlineMs, killSignal: "SIGKILL",
  });
  expect(stdout).toBe("");
}, pythonDeadlineMs + reportingAllowanceMs);
