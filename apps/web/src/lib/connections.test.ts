import { describe, expect, it } from "vitest";
import { type ConnectionDraft, draftOf, draftProblem, EMPTY_DRAFT, toAdd } from "./connections";

const pg: ConnectionDraft = {
  ...EMPTY_DRAFT,
  name: "ufc",
  kind: "postgres",
  host: "db.example",
  database: "ufc",
  user: "newsroom_reader",
  secret: "pw",
};

describe("database connections on Settings (ADR 0068)", () => {
  it("says what a draft lacks before a round trip", () => {
    expect(draftProblem({ ...EMPTY_DRAFT, name: "Bad Name" })).toMatch(/a-z/);
    expect(draftProblem({ ...EMPTY_DRAFT, name: "mma" })).toMatch(/path/);
    expect(draftProblem({ ...pg, host: "" })).toMatch(/host/);
    expect(draftProblem({ ...pg, port: "70000" })).toMatch(/port/);
    expect(draftProblem({ ...pg, port: "1e3" })).toMatch(/port/);
    expect(draftProblem({ ...pg, byUrl: true, secret: "mysql://x" })).toMatch(/postgresql/);
    expect(draftProblem({ ...pg, byUrl: true, secret: "" })).toMatch(/URL/); // a new one
    expect(draftProblem({ ...pg, byUrl: true, secret: "" }, [], true)).toBeNull(); // kept
    expect(draftProblem(pg)).toBeNull();
  });

  it("sends only what its kind uses, and a blank secret as keep-the-saved-one", () => {
    expect(toAdd({ ...EMPTY_DRAFT, name: "mma", path: " /data/mma.db " })).toEqual({
      settings: { name: "mma", kind: "sqlite", path: "/data/mma.db" },
    });
    expect(toAdd({ ...pg, port: "6543" })).toEqual({
      settings: {
        name: "ufc",
        kind: "postgres",
        host: "db.example",
        database: "ufc",
        user: "newsroom_reader",
        secret: "password",
        port: 6543,
      },
      secret: "pw",
    });
    expect(toAdd({ ...pg, secret: "" }).secret).toBeNull();
    expect(toAdd({ ...pg, secret: " pass word " }).secret).toBe(" pass word ");
    expect(toAdd({ ...pg, byUrl: true, secret: " postgresql://x\n" }).secret).toBe(
      "postgresql://x",
    );
    expect(toAdd({ ...pg, byUrl: true, secret: "postgresql://x" })).toEqual({
      settings: { name: "ufc", kind: "postgres", secret: "url" },
      secret: "postgresql://x",
    });
  });

  it("never lets a new connection take a name in use, which would replace it", () => {
    expect(draftProblem({ ...pg }, ["ufc"])).toMatch(/already a connection named ufc/);
    expect(draftProblem({ ...pg }, ["mma"])).toBeNull();
  });

  it("keeps a saved sslmode through a change", () => {
    const draft = draftOf({
      name: "ufc",
      kind: "postgres",
      host: "h",
      database: "d",
      user: "u",
      sslmode: "require",
      secret: "password",
    });
    expect(toAdd(draft).settings.sslmode).toBe("require");
  });

  it("opens a saved connection with no secret in it", () => {
    const draft = draftOf({
      name: "ufc",
      kind: "postgres",
      host: "h",
      database: "d",
      user: "u",
      port: 5433,
      secret: "password",
    });
    expect(draft).toMatchObject({ name: "ufc", host: "h", port: "5433", secret: "" });
  });
});
