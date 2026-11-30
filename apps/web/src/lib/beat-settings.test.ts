import { describe, expect, it } from "vitest";
import { shown, toSend } from "./beat-settings";

describe("step-1 settings (ADR 0052)", () => {
  it("shows the default until the owner changes it", () => {
    expect(shown({}, "auto_write")).toBe(true);
    expect(shown({ auto_write: false }, "auto_write")).toBe(false);
    expect(shown({}, "publish")).toEqual(["site_markdown"]);
  });

  it("sends only what the owner set", () => {
    expect(toSend({})).toBeNull();
    expect(toSend({ audience: "  ", voice: "" })).toBeNull(); // nothing really chosen
    expect(toSend({ audience: " New fans ", auto_write: false })).toEqual({
      audience: "New fans",
      auto_write: false,
    });
  });

  it("sends neutral when the owner clears the line", () => {
    expect(toSend({ editorial_line: "   " })).toEqual({ editorial_line: "" });
  });
});
