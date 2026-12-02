"use client";

import "@xyflow/react/dist/style.css";
import {
  Background,
  Controls,
  type Edge,
  Handle,
  type Node,
  type NodeProps,
  Position,
  ReactFlow,
} from "@xyflow/react";
import { KeyRound } from "lucide-react";
import { useMemo } from "react";
import { classes, Dot } from "@/components/editorial";
import type { ConnectionTable } from "@/lib/api-types";
import { BOX_WIDTH, lines, place } from "@/lib/erd";

/**
 * The connection's diagram (ADR 0069): every table and view as a box of its columns, with the
 * keys between them. What the owner's choices leave out is greyed, a name waiting for review
 * carries an orange dot, and a table's box opens its switches on the page below. The switches
 * themselves live in the list under it, where they can be reached from the keyboard.
 */

type Box = Node<{ table: ConnectionTable; chosen: boolean }, "table">;

const STATE_WORD: Record<ConnectionTable["state"], string> = {
  usable: "",
  off: "off",
  excluded: "excluded",
  pending: "waiting for review",
  hidden: "hidden",
};

function TableBox({ data }: NodeProps<Box>) {
  const { table, chosen } = data;
  const out = table.state !== "usable" && table.state !== "pending";
  return (
    <div
      style={{ width: BOX_WIDTH }}
      className={classes(
        "overflow-hidden rounded-content border border-rule-hairline bg-card text-left",
        chosen && "ring-2 ring-pane-accent",
      )}
    >
      <Handle type="target" position={Position.Left} className="opacity-0" />
      <Handle type="source" position={Position.Right} className="opacity-0" />
      <div
        className={classes(
          "flex h-10 items-center gap-2 border-b border-rule-hairline bg-muted px-3",
          out && "text-muted-foreground",
        )}
      >
        {table.state === "pending" ? <Dot tone="review" /> : null}
        <span className={classes("truncate text-footnote font-semibold", out && "line-through")}>
          {table.name}
        </span>
        <span className="ml-auto shrink-0 text-caption text-muted-foreground">
          {[table.kind === "view" ? "view" : "", STATE_WORD[table.state]]
            .filter(Boolean)
            .join(" · ")}
        </span>
      </div>
      <ul className="py-1">
        {table.columns.map((column) => {
          const gone = column.state !== "usable" && column.state !== "pending";
          return (
            <li
              key={column.name}
              className={classes(
                "flex h-6 items-center gap-2 px-3 text-caption",
                gone ? "text-muted-foreground" : "text-foreground",
              )}
            >
              {column.primary_key ? (
                <KeyRound aria-label="key" className="size-3 shrink-0" />
              ) : (
                <span className="size-3 shrink-0" />
              )}
              {column.state === "pending" ? <Dot tone="review" /> : null}
              <span className={classes("truncate", column.state === "off" && "line-through")}>
                {column.name}
              </span>
              <span className="ml-auto shrink-0 truncate text-muted-foreground">{column.type}</span>
            </li>
          );
        })}
        {table.columns.length === 0 ? (
          <li className="flex h-6 items-center px-3 text-caption text-muted-foreground">
            No columns readable
          </li>
        ) : null}
      </ul>
    </div>
  );
}

const NODE_TYPES = { table: TableBox };

export function Diagram({
  tables,
  chosen,
  onChoose,
}: {
  tables: ConnectionTable[];
  chosen: string | null;
  onChoose: (table: string) => void;
}) {
  const placed = useMemo(() => place(tables), [tables]);
  const nodes: Box[] = placed.map((p) => ({
    id: p.table.name,
    type: "table",
    position: { x: p.x, y: p.y },
    // Known sizes, so the first fit frames every box before any is measured
    width: BOX_WIDTH,
    height: p.height,
    data: { table: p.table, chosen: p.table.name === chosen },
    draggable: true,
    connectable: false,
  }));
  const edges: Edge[] = useMemo(
    () =>
      lines(tables).map((line) => ({
        id: line.id,
        source: line.source,
        target: line.target,
        label: line.kind === "key" ? line.label : undefined,
        style: {
          stroke: "var(--muted-foreground)",
          strokeDasharray: line.kind === "reads" ? "4 4" : undefined,
        },
        labelStyle: { fill: "var(--muted-foreground)", fontSize: "var(--text-caption)" },
        labelBgStyle: { fill: "var(--card)" },
      })),
    [tables],
  );
  return (
    <figure
      className="h-diagram overflow-hidden rounded-panel border border-rule-hairline bg-card"
      aria-label={`Diagram of ${tables.length} tables and the keys between them`}
    >
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={NODE_TYPES}
        onNodeClick={(_, node) => onChoose(node.id)}
        nodesConnectable={false}
        // The switches are in the list below, reached from the keyboard; the boxes are a view
        nodesFocusable={false}
        edgesFocusable={false}
        fitView
        fitViewOptions={{ padding: "48px" }}
        minZoom={0.2}
        proOptions={{ hideAttribution: false }}
      >
        <Background gap={16} size={1} color="var(--rule-hairline)" />
        <Controls showInteractive={false} position="bottom-right" />
      </ReactFlow>
    </figure>
  );
}
