import { spawn, spawnSync } from "node:child_process";
import { EventEmitter } from "node:events";
import { PassThrough } from "node:stream";
import { expect, it, vi } from "vitest";
import entry from "./index.js";

vi.mock("node:child_process", async (importOriginal) => ({
  ...await importOriginal<typeof import("node:child_process")>(),
  spawn: vi.fn(),
}));

// Capture the real definitions without starting a gateway.
vi.mock("openclaw/plugin-sdk/tool-plugin", () => ({
  defineToolPlugin: ({ tools }: { tools: (identity: (value: unknown) => unknown) => unknown }) =>
    tools((definition) => definition),
}));

type Tool = {
  name: string;
  execute: (args: object, config: object) => Promise<unknown>;
};
const status = (entry as unknown as Tool[]).find((tool) => tool.name === "icloud_alias_status")!;

function start(args: { verificationCode?: string } = {}, config: object = { appleId: "fixture" }) {
  const child = Object.assign(new EventEmitter(), {
    stdout: new PassThrough(),
    stderr: new PassThrough(),
    stdin: new PassThrough(),
    exitCode: null,
    kill: vi.fn(),
  });
  vi.mocked(spawn).mockReturnValueOnce(child as unknown as ReturnType<typeof spawn>);
  const result = status.execute(args, config);
  expect(spawn).toHaveBeenLastCalledWith(
    expect.stringMatching(/icloud-hme$/), ["status", "--wait-code"], expect.anything(),
  );
  return { child, result };
}

it("passes only launcher paths and configured account settings to the helper", async () => {
  const paths = {
    PATH: "/fixture/bin",
    HOME: "/fixture/home",
    OPENCLAW_ICLOUD_ALIAS_HOME: "/fixture/session",
    OPENCLAW_ICLOUD_ALIAS_VENV: "/fixture/venv",
    OPENCLAW_ICLOUD_ALIAS_PYTHON: "/fixture/python",
  };
  try {
    for (const [key, value] of Object.entries(paths)) vi.stubEnv(key, value);
    for (const key of ["OPENCLAW_GATEWAY_TOKEN", "OTHER_KEY", "PIP_INDEX_URL", "BASH_ENV",
      "PYTHONPATH", "ICLOUD_APPLE_ID", "ICLOUD_PASSWORD", "ICLOUD_CHINA_MAINLAND"]) {
      vi.stubEnv(key, "ambient");
    }
    const { child, result } = start({}, { appleId: "fixture", password: "synthetic", chinaMainland: true });
    child.stdout.end('{"status":"ready"}');
    child.emit("close", 0);
    await result;
    const env = vi.mocked(spawn).mock.calls.at(-1)![2]?.env;
    const expected = {
      ...paths,
      ICLOUD_APPLE_ID: "fixture",
      ICLOUD_PASSWORD: "synthetic",
      ICLOUD_CHINA_MAINLAND: "1",
    };
    // Check names first so a regression never prints unrelated environment values.
    expect(Object.keys(env!).sort()).toEqual(Object.keys(expected).sort());
    expect(env).toEqual(expected);
  } finally {
    vi.unstubAllEnvs();
  }
});

it("keeps successful status output", async () => {
  const { child, result } = start();
  child.stdout.end('{"status":"ready","aliasCount":1}');
  child.emit("close", 0);
  await expect(result).resolves.toEqual({ status: "ready", aliasCount: 1 });
});

it.each(["", "fixture-output", '{"status":"error","error":"fixture-detail"}'])(
  "uses a fixed error on helper failure (%s)", async (output) => {
    const { child, result } = start();
    child.stderr.end("fixture-diagnostic");
    child.stdout.end(output);
    child.emit("close", 1);
    await expect(result).rejects.toEqual(new Error("iCloud helper failed."));
  },
);

it("uses a fixed error when the process cannot start", async () => {
  const { child, result } = start();
  child.emit("error", new Error("fixture-start"));
  child.emit("close", 1);
  await expect(result).rejects.toEqual(new Error("Could not start iCloud helper."));
});

it("keeps Python validation and timeout failures independent of exception text", () => {
  const result = spawnSync("python3", ["-I", "-S", "-B", "-c", `
import argparse, sys
sys.path.append("bin")
import icloud_hme as helper

# Avoid importing unittest.mock and asyncio on the timed startup path.
class Challenge:
    requires_2fa = True

    def validate_2fa_code(self, code):
        raise ValueError("fixture-detail")

    def request_2fa_code(self):
        return True

api = Challenge()
helper.emit(helper.ensure_authenticated(api, argparse.Namespace(wait_code=False, code="fixture")))
helper.read_code_line = lambda: None
helper.ensure_authenticated(api, argparse.Namespace(wait_code=True, code=""))
`], { encoding: "utf8", env: { PATH: process.env.PATH } });
  expect(result.status).toBe(1);
  expect(result.stderr).toBe("");
  const lines = result.stdout.trim().split("\n").map((line) => JSON.parse(line));
  expect(lines).toEqual([
    { status: "invalid_code", message: "That verification code was not accepted. Retry without a code to request a fresh code." },
    expect.objectContaining({ status: "2fa_required" }),
    { status: "error", error: "Timed out waiting for the 2FA code. Retry to request a fresh code." },
  ]);
});

it("also replaces synchronous launch diagnostics", async () => {
  vi.mocked(spawn).mockImplementationOnce(() => { throw new Error("fixture-start"); });
  await expect(status.execute({}, { appleId: "fixture" }))
    .rejects.toEqual(new Error("Could not start iCloud helper."));
});

it.each([
  { outcome: "success", output: '{"status":"ready","aliasCount":1}', error: null },
  {
    outcome: "timeout",
    output: '{"status":"error","error":"Timed out waiting for the 2FA code. fixture-detail"}',
    error: "iCloud helper failed.",
  },
  {
    outcome: "premature close",
    output: "",
    error: "The iCloud sign-in session ended before the code was accepted. Call again to request a fresh code.",
  },
])("consumes the pending challenge once on $outcome", async ({ output, error }) => {
  vi.mocked(spawn).mockClear();
  const { child, result } = start();
  child.stdout.write('{"status":"2fa_required"}\n');
  await expect(result).resolves.toEqual({ status: "2fa_required" });

  const args = { verificationCode: "123456" };
  const completion = status.execute(args, { appleId: "fixture" });
  expect(spawn).toHaveBeenCalledTimes(1);
  expect(child.stdin.read().toString()).toBe("123456\n");
  expect(child.stdin.writableEnded).toBe(true);
  child.stderr.end("fixture-diagnostic");
  child.stdout.end(output);
  child.emit("close", error ? 1 : 0);
  if (error) {
    await expect(completion).rejects.toEqual(new Error(error));
  } else {
    await expect(completion).resolves.toEqual({ status: "ready", aliasCount: 1 });
  }

  const fresh = start(args);
  expect(spawn).toHaveBeenCalledTimes(2);
  expect(fresh.child.stdin.read()).toBeNull();
  fresh.child.stdout.end('{"status":"ready","aliasCount":2}');
  fresh.child.emit("close", 0);
  await expect(fresh.result).resolves.toEqual({ status: "ready", aliasCount: 2 });
});

it("handles a broken stdin before the first helper reply", async () => {
  const { child, result } = start();
  child.stdin.emit("error", new Error("fixture-detail"));
  await expect(result).rejects.toEqual(new Error("iCloud helper failed."));
  expect(child.kill).toHaveBeenCalledOnce();
  child.emit("close", 1);
});

it.each(["throw", "EPIPE"])("fails safely when writable stdin breaks during submission (%s)", async (mode) => {
  vi.mocked(spawn).mockClear();
  const { child, result } = start();
  child.stdout.write('{"status":"2fa_required"}\n');
  await expect(result).resolves.toEqual({ status: "2fa_required" });

  const failure = new Error("fixture-detail");
  if (mode === "throw") {
    vi.spyOn(child.stdin, "end").mockImplementationOnce(() => { throw failure; });
  }
  const completion = status.execute({ verificationCode: "123456" }, { appleId: "fixture" });
  if (mode === "EPIPE") {
    expect(child.stdin.read().toString()).toBe("123456\n");
    await Promise.resolve();
    child.stdin.emit("error", Object.assign(failure, { code: "EPIPE" }));
  }
  await expect(completion).rejects.toEqual(new Error(
    "The iCloud sign-in session ended before the code was accepted. Call again to request a fresh code.",
  ));
  expect(child.kill).toHaveBeenCalledOnce();
  expect(spawn).toHaveBeenCalledOnce();
  child.emit("close", 1);
  child.stdin.emit("error", failure);
});

it("does not send a code to a helper whose stdin failed while waiting", async () => {
  const { child, result } = start();
  child.stdout.write('{"status":"2fa_required"}\n');
  await expect(result).resolves.toEqual({ status: "2fa_required" });
  child.stdin.emit("error", new Error("fixture-detail"));
  expect(child.kill).toHaveBeenCalledOnce();

  const fresh = start({ verificationCode: "123456" });
  expect(child.stdin.read()).toBeNull();
  expect(fresh.child.stdin.read()).toBeNull();
  child.emit("close", 1);
  fresh.child.stdout.end('{"status":"ready"}');
  fresh.child.emit("close", 0);
  await expect(fresh.result).resolves.toEqual({ status: "ready" });
});
