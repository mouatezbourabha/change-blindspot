"use client";

import { Background, Controls, Handle, Position, ReactFlow, type Edge, type Node, type NodeProps } from "@xyflow/react";
import { useMemo } from "react";
import { buildImpactGraph, type GraphNode } from "@/lib/impact-graph";
import type { Affected } from "@/lib/api";
import { cn } from "@/lib/utils";
import { t } from "@/lib/i18n";

type ComponentNode = Node<GraphNode & { chosen: boolean }, "component">;

function ComponentBox({ data }: NodeProps<ComponentNode>) {
  return (
    <div
      className={cn(
        "w-[230px] rounded-md border bg-surface px-3 py-1.5",
        data.role === "target" ? "border-origin" : "border-input",
        data.role === "tests" && "bg-raised",
        data.potential && "border-dashed",
        data.breaks && "border-breaks",
        data.chosen && "outline-2 outline-offset-2 outline-origin",
      )}
    >
      <Handle type="target" position={Position.Left} isConnectable={false} />
      <p className={cn("code truncate leading-tight", data.role === "target" && "text-origin")} title={data.id}>
        {data.label}
      </p>
      <p className="truncate text-[11px] leading-tight text-quiet" title={data.detail}>
        {data.breaks ? t("no longer compiles") : data.detail}
      </p>
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </div>
  );
}
const nodeTypes = { component: ComponentBox };

/** The change on the left, and what depends on it, one column per step. */
export function ImpactGraph({
  targets,
  affected,
  broken,
  chosen,
  onChoose,
}: {
  targets: readonly string[];
  affected: readonly Affected[];
  broken: ReadonlySet<string>;
  chosen: string | undefined;
  onChoose: (id: string) => void;
}) {
  const graph = useMemo(() => buildImpactGraph(targets, affected, broken), [targets, affected, broken]);
  const nodes: ComponentNode[] = graph.nodes.map((n) => ({
    id: n.id,
    type: "component",
    position: { x: n.x, y: n.y },
    width: 230,
    height: 44,
    data: { ...n, chosen: n.id === chosen },
    ariaLabel: `${n.label}, ${n.role === "target" ? t("changed") : t("{0} steps away", n.depth)}`,
  }));
  const edges: Edge[] = graph.edges.map((e) => ({
    id: e.id,
    source: e.source,
    target: e.target,
    style: { strokeDasharray: e.potential ? "4 4" : undefined, strokeWidth: 1.2 },
  }));
  // As tall as its tallest column needs, within reason.
  const height = Math.min(440, Math.max(200, 140 + Math.max(...graph.nodes.map((n) => n.y), 0)));
  return (
    <div>
      <div className="overflow-hidden rounded-lg border border-line" style={{ height }}>
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={nodeTypes}
          onNodeClick={(_, node) => onChoose(node.id)}
          nodesDraggable={false}
          nodesConnectable={false}
          edgesFocusable={false}
          fitView
          fitViewOptions={{ maxZoom: 1, minZoom: 0.45, padding: "26px" }}
          minZoom={0.15}
          maxZoom={1.6}
        >
          <Background gap={22} size={1} color="var(--line)" />
          <Controls showInteractive={false} position="top-right" orientation="horizontal" />
        </ReactFlow>
      </div>
      <p className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-sm text-quiet">
        <span><i className="mr-1.5 inline-block h-2.5 w-4 rounded-xs border border-origin align-[-1px]" />{t("changed")}</span>
        <span><i className="mr-1.5 inline-block h-2.5 w-4 rounded-xs border border-input align-[-1px]" />{t("depends on it")}</span>
        <span><i className="mr-1.5 inline-block h-2.5 w-4 rounded-xs border border-dashed border-input align-[-1px]" />{t("potentially")}</span>
        <span><i className="mr-1.5 inline-block h-2.5 w-4 rounded-xs border border-input bg-raised align-[-1px]" />{t("test file")}</span>
        {broken.size > 0 && (
          <span><i className="mr-1.5 inline-block h-2.5 w-4 rounded-xs border border-breaks align-[-1px]" />{t("no longer compiles")}</span>
        )}
        {graph.hidden > 0 && <span>{graph.hidden} {t("farther components are only in the list.")}</span>}
      </p>
    </div>
  );
}
