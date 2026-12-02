import { Graph, layout } from "@dagrejs/dagre";
import type { ConnectionTable } from "./api-types";

/**
 * The connection's diagram (ADR 0069): each table and view a box of its columns, laid out by
 * dagre so the tables a key points at sit to the right of the ones pointing. Lines for the
 * foreign keys the schema declares, and dashed ones from a view to the tables it reads. Pure,
 * so the layout is tested without a browser.
 */

export const BOX_WIDTH = 248;
const HEADER = 40;
const ROW = 24;
const FOOT = 8;

export type Placed = {
  table: ConnectionTable;
  x: number; // top-left, as React Flow places a node
  y: number;
  height: number;
};

export type Line = {
  id: string;
  source: string;
  target: string;
  kind: "key" | "reads";
  label: string; // the key's columns, or "reads"
};

export function boxHeight(table: ConnectionTable): number {
  return HEADER + Math.max(1, table.columns.length) * ROW + FOOT;
}

/** The lines between tables: a foreign key to a table that's there, and a view's reads. */
export function lines(tables: ConnectionTable[]): Line[] {
  const names = new Set(tables.map((t) => t.name));
  const found: Line[] = [];
  for (const table of tables) {
    for (const key of table.foreign_keys) {
      if (!names.has(key.table) || key.table === table.name) continue;
      const label = key.columns.join(", ");
      found.push({
        id: `key:${table.name}:${label}->${key.table}`,
        source: table.name,
        target: key.table,
        kind: "key",
        label,
      });
    }
    for (const read of table.reads ?? []) {
      if (!names.has(read) || read === table.name) continue;
      found.push({
        id: `reads:${table.name}->${read}`,
        source: table.name,
        target: read,
        kind: "reads",
        label: "reads",
      });
    }
  }
  return found;
}

/** Where each box goes: left to right along the keys, tables with no keys in their own rows. */
export function place(tables: ConnectionTable[]): Placed[] {
  const graph = new Graph();
  graph.setGraph({ rankdir: "LR", nodesep: 32, ranksep: 96, marginx: 16, marginy: 16 });
  graph.setDefaultEdgeLabel(() => ({}));
  for (const table of tables) {
    graph.setNode(table.name, { width: BOX_WIDTH, height: boxHeight(table) });
  }
  for (const line of lines(tables)) graph.setEdge(line.source, line.target);
  layout(graph);
  return tables.map((table) => {
    const node = graph.node(table.name);
    const height = boxHeight(table);
    return { table, x: node.x - BOX_WIDTH / 2, y: node.y - height / 2, height };
  });
}
