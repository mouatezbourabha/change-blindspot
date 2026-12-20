import type { Affected, Dependency } from "./api.ts";
import { fileOf, plural, shortName } from "./format.ts";
import { t } from "./i18n.ts";

export type GraphNode = {
  id: string;
  label: string;
  detail: string;
  role: "target" | "component" | "tests";
  depth: number;
  potential: boolean;
  breaks: boolean;
  x: number;
  y: number;
};
export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  relation: string;
  potential: boolean;
}
export interface ImpactGraph {
  nodes: GraphNode[];
  edges: GraphEdge[];
  hidden: number;
}

const count = (tests: number) =>
  tests === 0 ? t("set-up code") : plural(tests, "test");

const COLUMN = 290;
const ROW = 58;

/**
 * Lays out an impact from left to right: the targets, then one column per step of distance. Every
 * component hangs from the one that leads to it on its nearest path. Tests are grouped by file.
 */
export function buildImpactGraph(
  targets: readonly string[],
  affected: readonly Affected[],
  broken: ReadonlySet<string>,
  limit = 60,
): ImpactGraph {
  const testFiles = new Map<string, Affected[]>();
  const components: Affected[] = [];
  for (const a of affected) {
    // A test, or something declared inside one.
    if (a.is_test || a.id.includes("#test:")) testFiles.set(a.file, [...(testFiles.get(a.file) ?? []), a]);
    else components.push(a);
  }

  type Draft = Omit<GraphNode, "x" | "y"> & { via: Dependency | undefined };
  const drafts: Draft[] = targets.map((id) => ({
    id, label: shortName(id), detail: fileOf(id), role: "target", depth: 0,
    potential: false, breaks: broken.has(id), via: undefined,
  }));
  const isTarget = new Set(targets);
  for (const a of components) {
    if (isTarget.has(a.id)) continue;
    drafts.push({
      id: a.id, label: shortName(a.id), detail: a.id.includes("#") ? a.file : t("imports it"),
      role: "component", depth: a.depth, potential: a.status === "potential",
      breaks: broken.has(a.id), via: a.path.at(-1),
    });
  }
  for (const [file, tests] of testFiles) {
    const nearest = tests.reduce((x, y) => (y.depth < x.depth ? y : x));
    drafts.push({
      id: `tests:${file}`, label: shortName(file),
      detail: count(tests.filter((t) => t.is_test).length), role: "tests",
      depth: nearest.depth, potential: tests.every((t) => t.status === "potential"),
      breaks: tests.some((t) => broken.has(t.id)), via: nearest.path.at(-1),
    });
  }

  // Nearest first, so that what is cut is what is farthest.
  const order = drafts.map((d, i) => [d, i] as const).sort(([a, i], [b, j]) => a.depth - b.depth || i - j);
  const shown = order.slice(0, limit).map(([d]) => d);
  const present = new Set(shown.map((d) => d.id));
  const parentOf = (d: Draft): string | undefined => {
    const parent = d.via?.target;
    if (!parent || !present.has(parent)) {
      // A class or file is the target, and the path starts at one of its members.
      return targets.find((t) => parent === t || parent?.startsWith(`${t}.`) || parent?.startsWith(`${t}#`));
    }
    return parent;
  };

  // Each column follows the order of the previous one, which keeps most edges from crossing.
  const columns = new Map<number, Draft[]>();
  for (const d of shown) columns.set(d.depth, [...(columns.get(d.depth) ?? []), d]);
  const rank = new Map<string, number>();
  const tallest = Math.max(...[...columns.values()].map((c) => c.length), 1);
  const nodes: GraphNode[] = [];
  for (const depth of [...columns.keys()].sort((a, b) => a - b)) {
    const column = columns.get(depth) ?? [];
    const key = (d: Draft) => rank.get(parentOf(d) ?? "") ?? 0;
    column.sort((a, b) => key(a) - key(b));
    const top = ((tallest - column.length) * ROW) / 2;
    column.forEach((d, i) => {
      rank.set(d.id, top + i * ROW);
      const { via: _, ...node } = d;
      nodes.push({ ...node, x: depth * COLUMN, y: top + i * ROW });
    });
  }
  const edges = shown.flatMap((d) => {
    const parent = parentOf(d);
    return d.via && parent && parent !== d.id
      ? [{
          id: `${parent}->${d.id}`, source: parent, target: d.id, relation: d.via.relation,
          potential: d.via.status === "potential",
        }]
      : [];
  });
  return { nodes, edges, hidden: drafts.length - shown.length };
}
