import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { Type } from "typebox";
import { Check } from "typebox/value";
import limits from "../bin/input-limits.json" with { type: "json" };
import { defineToolPlugin } from "openclaw/plugin-sdk/tool-plugin";
const pluginRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const helper = path.join(pluginRoot, "bin", "icloud-hme");
// Reject NUL and unpaired surrogates before converting strings to process arguments.
const textPattern = String.raw `^[^\x00\ud800-\udfff]*$`;
const aliasPart = String.raw `[^\s@\x00-\x1f\x7f-\x9f\ud800-\udfff]+`;
const inputs = {
    verificationCode: Type.String({
        minLength: limits.codeDigits,
        maxLength: limits.codeDigits,
        pattern: "^[0-9]+$",
        description: "Six-digit Apple two-factor code, if 2fa_required was returned.",
    }),
    label: Type.String({
        maxLength: limits.label,
        pattern: textPattern,
        description: "Short label for the alias, e.g. the service it is for (default OpenClaw).",
    }),
    note: Type.String({
        maxLength: limits.note,
        pattern: textPattern,
        description: "Optional note stored with the alias.",
    }),
    alias: Type.String({
        minLength: 1,
        maxLength: limits.alias,
        pattern: `^ *${aliasPart}(?:@${aliasPart})? *$`,
        description: "Alias email address or anonymousId to delete.",
    }),
    limit: Type.Integer({
        minimum: 1,
        maximum: limits.limit,
        description: "Optional maximum aliases to return (default: all).",
    }),
};
function checkInput(field, value) {
    if (!Check(inputs[field], value))
        throw new Error(`Invalid ${field}.`);
}
// One in-flight 2FA challenge per (account, command). pyicloud's newer 2FA
// challenge is single-use and lives in the helper process, so the process
// must stay alive between the "code requested" call and the "code submitted"
// call, with the code piped to its stdin.
const pendingByKey = new Map();
function helperEnv(config) {
    // The gateway also holds credentials for unrelated services.
    const env = Object.create(null);
    for (const key of [
        "PATH",
        "HOME",
        "OPENCLAW_ICLOUD_ALIAS_HOME",
        "OPENCLAW_ICLOUD_ALIAS_VENV",
        "OPENCLAW_ICLOUD_ALIAS_PYTHON",
    ]) {
        const value = process.env[key];
        if (value !== undefined)
            env[key] = value;
    }
    env.ICLOUD_APPLE_ID = config.appleId ?? "";
    env.ICLOUD_PASSWORD = config.password ?? "";
    env.ICLOUD_CHINA_MAINLAND = config.chinaMainland ? "1" : "0";
    return env;
}
function tryParse(value) {
    if (!value)
        return null;
    try {
        const parsed = JSON.parse(value.trim());
        return parsed && typeof parsed === "object" ? parsed : null;
    }
    catch {
        return null;
    }
}
const lookupWarning = "The address was reserved, but the alias details could not be retrieved.";
const helperFailure = "iCloud helper failed.";
function startHelper(command, args, config) {
    return new Promise((resolve, reject) => {
        const startError = "Could not start iCloud helper.";
        let child;
        try {
            child = spawn(helper, [command, ...args, "--wait-code"], {
                env: helperEnv(config),
                stdio: ["pipe", "pipe", "ignore"],
            });
        }
        catch {
            reject(new Error(startError));
            return;
        }
        let buffer = "";
        let settled = false;
        let finishFinal;
        const final = new Promise((resolveFinal) => {
            finishFinal = resolveFinal;
        });
        const fail = (message) => {
            if (!settled) {
                settled = true;
                reject(new Error(message));
            }
            finishFinal(null);
        };
        let stopped = false;
        const abort = () => {
            if (stopped)
                return;
            stopped = true;
            fail(helperFailure);
            child.stdin.destroy();
            try {
                child.kill();
            }
            catch {
                // The helper may have exited while the pipe was closing.
            }
        };
        // Keep listening after cleanup: a queued pipe error can arrive after close.
        child.stdin.on("error", abort);
        const handleLine = (line) => {
            const parsed = tryParse(line);
            if (!parsed)
                return;
            if (!settled) {
                settled = true;
                if (parsed.status === "2fa_required") {
                    resolve({ result: parsed, pending: { child, final, abort } });
                }
                else {
                    resolve({ result: parsed });
                    finishFinal(null);
                }
            }
            else {
                finishFinal(parsed);
            }
        };
        child.stdout.setEncoding("utf8");
        child.stdout.on("data", (chunk) => {
            buffer += chunk;
            let idx = buffer.indexOf("\n");
            while (idx >= 0) {
                const line = buffer.slice(0, idx).trim();
                buffer = buffer.slice(idx + 1);
                if (line)
                    handleLine(line);
                idx = buffer.indexOf("\n");
            }
        });
        child.on("error", () => {
            fail(startError);
        });
        child.on("close", () => {
            stopped = true;
            if (buffer.trim()) {
                handleLine(buffer.trim());
                buffer = "";
            }
            fail(helperFailure);
        });
    });
}
function failOnError(result) {
    if (result.status === "error") {
        throw new Error(helperFailure);
    }
    return result;
}
function killPendingForAccount(accountKey, exceptKey) {
    for (const [key, pending] of pendingByKey) {
        if (!key.startsWith(accountKey + "|") || key === exceptKey)
            continue;
        pendingByKey.delete(key);
        pending.abort();
    }
}
async function runHelper(command, args, config, verificationCode) {
    if (verificationCode !== undefined)
        checkInput("verificationCode", verificationCode);
    if (!config.appleId) {
        throw new Error("iCloud is not configured. Set appleId and password in the icloud-alias plugin config, then retry.");
    }
    const accountKey = config.appleId.trim().toLowerCase();
    const key = `${accountKey}|${command}`;
    if (verificationCode !== undefined) {
        const pending = pendingByKey.get(key);
        if (pending && pending.child.exitCode === null && pending.child.stdin.writable) {
            pendingByKey.delete(key);
            try {
                pending.child.stdin.end(`${verificationCode}\n`);
            }
            catch {
                pending.abort();
            }
            const result = await pending.final;
            if (!result) {
                throw new Error("The iCloud sign-in session ended before the code was accepted. Call again to request a fresh code.");
            }
            return failOnError(result);
        }
        if (pending)
            pendingByKey.delete(key);
        killPendingForAccount(accountKey);
        // No live challenge (expired, gateway restarted, or different command):
        // start over and request a fresh code.
        const started = await startHelper(command, args, config);
        if (started.pending) {
            pendingByKey.set(key, started.pending);
            return {
                ...started.result,
                message: "The previous sign-in challenge was no longer valid, so a fresh code was requested. Ask the user for the new 6-digit code, then call again with verificationCode.",
            };
        }
        return failOnError(started.result);
    }
    killPendingForAccount(accountKey);
    const started = await startHelper(command, args, config);
    if (started.pending) {
        pendingByKey.set(key, started.pending);
        return started.result;
    }
    return failOnError(started.result);
}
function summarizeAlias(alias) {
    if (!alias || typeof alias !== "object")
        return null;
    const a = alias;
    return {
        email: a.hme ?? a.email ?? null,
        anonymousId: a.anonymousId ?? a.anonymous_id ?? null,
        label: a.label ?? null,
        note: a.note ?? null,
        isActive: a.isActive ?? null,
        createdAt: a.createdAt ?? a.createTimestamp ?? null,
    };
}
export default defineToolPlugin({
    id: "icloud-alias",
    name: "iCloud Private Email Alias",
    description: "Create and list iCloud+ Hide My Email private email aliases using the user's iCloud account (reverse-engineered iCloud web API via pyicloud).",
    configSchema: Type.Object({
        appleId: Type.Optional(Type.String({ description: "Apple ID email address for the iCloud account." })),
        password: Type.Optional(Type.String({
            description: "Apple ID password. Only needed to establish or renew the trusted session; may be removed after sign-in succeeds.",
        })),
        chinaMainland: Type.Optional(Type.Boolean({ description: "Use the China mainland iCloud endpoints (default false)." })),
    }),
    tools: (tool) => [
        tool({
            name: "icloud_alias_create",
            label: "Create iCloud Private Email Alias",
            description: "Create a new iCloud+ Hide My Email (private) email alias and reserve it with a label. First call (no code) requests an Apple 2FA code and returns 2fa_required; ask the user for the 6-digit code shown on their trusted Apple device, then call again with verificationCode. If status is invalid_code, ask for a fresh code. Never invent a code.",
            parameters: Type.Object({
                label: Type.Optional(inputs.label),
                note: Type.Optional(inputs.note),
                verificationCode: Type.Optional(inputs.verificationCode),
            }),
            workspaceAccess: false,
            execute: async ({ label, note, verificationCode }, config) => {
                const args = [];
                if (label !== undefined) {
                    checkInput("label", label);
                    args.push(`--label=${label}`);
                }
                if (note !== undefined) {
                    checkInput("note", note);
                    args.push(`--note=${note}`);
                }
                const result = await runHelper("create", args, config, verificationCode);
                if (result.status === "created") {
                    return {
                        status: "created",
                        email: result.email,
                        label: result.label,
                        note: result.note,
                        alias: summarizeAlias(result.alias),
                        ...(result.message === lookupWarning ? { message: lookupWarning } : {}),
                    };
                }
                return result;
            },
        }),
        tool({
            name: "icloud_alias_delete",
            label: "Delete iCloud Private Email Alias",
            description: "Permanently delete an iCloud+ Hide My Email alias by email address or anonymousId. Irreversible: only call when the user explicitly asks to delete that specific alias, and confirm it first.",
            parameters: Type.Object({
                alias: inputs.alias,
                verificationCode: Type.Optional(inputs.verificationCode),
            }),
            workspaceAccess: false,
            execute: async ({ alias, verificationCode }, config) => {
                checkInput("alias", alias);
                const result = await runHelper("delete", [`--alias=${alias}`], config, verificationCode);
                if (result.status === "deleted") {
                    return { status: "deleted", anonymousId: result.anonymousId, email: result.email };
                }
                return result;
            },
        }),
        tool({
            name: "icloud_alias_list",
            label: "List iCloud Private Email Aliases",
            description: "List existing iCloud+ Hide My Email aliases with email, label, note, active state and id. Read-only. If the result is 2fa_required, ask the user for the code and retry with verificationCode.",
            parameters: Type.Object({
                includeInactive: Type.Optional(Type.Boolean({ description: "Include deactivated aliases (default false)." })),
                limit: Type.Optional(inputs.limit),
                verificationCode: Type.Optional(inputs.verificationCode),
            }),
            workspaceAccess: false,
            execute: async ({ includeInactive, limit, verificationCode }, config) => {
                const args = [];
                if (limit !== undefined) {
                    checkInput("limit", limit);
                    args.push("--limit", String(limit));
                }
                if (includeInactive)
                    args.push("--include-inactive");
                const result = await runHelper("list", args, config, verificationCode);
                if (result.status !== "ok")
                    return result;
                const aliases = Array.isArray(result.aliases) ? result.aliases.map(summarizeAlias).filter(Boolean) : [];
                return { status: "ok", count: aliases.length, aliases };
            },
        }),
        tool({
            name: "icloud_alias_status",
            label: "iCloud Private Email Status",
            description: "Check whether the configured iCloud account is signed in and whether Hide My Email is reachable. Returns ready, 2fa_required or an error. Read-only.",
            parameters: Type.Object({
                verificationCode: Type.Optional(inputs.verificationCode),
            }),
            workspaceAccess: false,
            execute: async ({ verificationCode }, config) => {
                return runHelper("status", [], config, verificationCode);
            },
        }),
    ],
});
