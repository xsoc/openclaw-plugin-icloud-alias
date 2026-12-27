import { describe, expect, it } from "vitest";
import entry from "./index.js";
import { getToolPluginMetadata } from "openclaw/plugin-sdk/tool-plugin";

describe("icloud-alias", () => {
  it("declares tool metadata", () => {
    expect(getToolPluginMetadata(entry)?.tools.map((tool) => tool.name)).toEqual([
      "icloud_alias_create",
      "icloud_alias_delete",
      "icloud_alias_list",
      "icloud_alias_status",
    ]);
  });
});
