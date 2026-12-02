import { describe, expect, it } from "vitest";
import type { ConnectionTable } from "./api-types";
import { BOX_WIDTH, boxHeight, lines, place } from "./erd";

function table(name: string, extra: Partial<ConnectionTable> = {}): ConnectionTable {
  return {
    name,
    kind: "table",
    state: "usable",
    columns: [
      {
        name: "id",
        type: "INTEGER",
        nullable: false,
        primary_key: true,
        generated: false,
        state: "usable",
      },
    ],
    foreign_keys: [],
    ...extra,
  };
}

const MEMBERS = table("members");
const VOTES = table("votes");
const BRIDGE = table("member_votes", {
  foreign_keys: [
    { columns: ["member_id"], table: "members", references: ["id"] },
    { columns: ["vote_id"], table: "votes", references: ["id"] },
  ],
});
const VIEW = table("vote_tallies", { kind: "view", reads: ["member_votes"] });

describe("the connection's diagram", () => {
  it("draws a line for each key, and a dashed one for what a view reads", () => {
    const drawn = lines([MEMBERS, VOTES, BRIDGE, VIEW]);
    expect(drawn.map((l) => [l.source, l.target, l.kind, l.label])).toEqual([
      ["member_votes", "members", "key", "member_id"],
      ["member_votes", "votes", "key", "vote_id"],
      ["vote_tallies", "member_votes", "reads", "reads"],
    ]);
  });

  it("draws no line to a table that isn't there, or to itself", () => {
    const self = table("people", {
      foreign_keys: [
        { columns: ["boss_id"], table: "people", references: ["id"] },
        { columns: ["team_id"], table: "other.teams", references: ["id"] },
      ],
      reads: ["?"],
    });
    expect(lines([self])).toEqual([]);
  });

  it("places what a key points at to the right of what points at it", () => {
    const placed = Object.fromEntries(
      place([MEMBERS, VOTES, BRIDGE, VIEW]).map((p) => [p.table.name, p]),
    );
    expect(placed.member_votes?.x).toBeLessThan(placed.members?.x ?? 0);
    expect(placed.vote_tallies?.x).toBeLessThan(placed.member_votes?.x ?? 0);
    // Boxes never overlap
    const boxes = Object.values(placed);
    for (const a of boxes)
      for (const b of boxes) {
        if (a === b) continue;
        const apart =
          a.x + BOX_WIDTH <= b.x ||
          b.x + BOX_WIDTH <= a.x ||
          a.y + a.height <= b.y ||
          b.y + b.height <= a.y;
        expect(apart).toBe(true);
      }
  });

  it("makes a box tall enough for its columns", () => {
    expect(boxHeight(MEMBERS)).toBeLessThan(boxHeight(table("wide", { columns: [] })) + 1);
    const wide = table("wide", { columns: [...MEMBERS.columns, ...MEMBERS.columns] });
    expect(boxHeight(wide)).toBeGreaterThan(boxHeight(MEMBERS));
  });
});
