import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";
import { failureText, type Affected, type Dependency } from "../lib/api.ts";
import { fileOf, place, plural, sentence, shortName, when } from "../lib/format.ts";
import { FRENCH } from "../lib/fr.ts";
import { preferredLanguage, setLanguage, t } from "../lib/i18n.ts";
import { buildImpactGraph } from "../lib/impact-graph.ts";
import { signatureOf } from "../lib/signature.ts";

const edge = (source: string, target: string, status: "confirmed" | "potential" = "confirmed"): Dependency => ({
  source, target, relation: "calls", file: fileOf(source), lines: [1], status,
  detection: "type_checker", type_only: false,
});
const affected = (id: string, ...path: Dependency[]): Affected => ({
  id, file: fileOf(id), depth: path.length, origins: ["a.ts#f"], path, explanation: "",
  status: path.some((d) => d.status === "potential") ? "potential" : "confirmed",
  from_base: false, is_test: id.includes("#test:"), is_changed: false,
});

test("names are shortened without losing what tells them apart", () => {
  assert.equal(shortName("src/order.ts#Order.markPaid"), "Order.markPaid");
  assert.equal(shortName("a.test.ts#test:adds > tax"), "adds > tax");
  assert.equal(shortName("a.ts#>inner"), "inner");
  assert.equal(shortName("src/pricing/tax.ts"), "tax.ts");
  assert.equal(place("a.ts", [3, 9]), "a.ts:3,9");
  assert.equal(plural(1, "test"), "1 test");
  assert.equal(plural(1200, "test"), "1,200 tests");
});

test("every text of the interface has a French translation", () => {
  const sources = ["app", "components", "lib"].flatMap((folder) =>
    (readdirSync(folder, { recursive: true }) as string[])
      .filter((f) => /\.tsx?$/.test(f) && !/fr\.ts|api-types|^ui/.test(f))
      .map((f) => readFileSync(`${folder}/${f}`, "utf8")),
  );
  const used = new Set<string>();
  for (const source of sources) {
    for (const m of source.matchAll(/\bt\(\s*"((?:[^"\\]|\\.)+)"/g)) used.add(m[1]!);
    for (const m of source.matchAll(/\bt\([^"()]+\? "([^"]+)" : "([^"]+)"/g)) used.add(m[1]!).add(m[2]!);
    for (const m of source.matchAll(/(?:label|title|field): "([^"]+)"/g)) used.add(m[1]!);
    for (const m of source.matchAll(/\["[a-z_]+", "([A-Z][^"]+)"\]/g)) used.add(m[1]!);
    for (const m of source.matchAll(/plural\([^,]+(?:\([^)]*\))?[^,]*, "([^"]+)"(?:, "([^"]+)")?\)/g)) {
      used.add(m[1]!).add(m[2] ?? `${m[1]}s`);
    }
  }
  assert.ok(used.size > 180, `only ${used.size} texts found`);
  assert.deepEqual([...used].filter((text) => !(text in FRENCH)), []);
});

test("French follows its own rules", () => {
  setLanguage("fr");
  try {
    assert.equal(plural(0, "test"), "0 test");
    assert.equal(plural(2, "analysis", "analyses"), "2 analyses");
    assert.equal(t("Remove {0}", "computeTax"), "Retirer computeTax");
    assert.equal(sentence("missing_tests"), "Tests manquants");
    assert.equal(when("2026-12-18T09:05:00", new Date("2026-12-20T15:00:00")), "18 déc., 09:05");
  } finally {
    setLanguage("en");
  }
  assert.equal(preferredLanguage(null, "fr-FR"), "fr");
  assert.equal(preferredLanguage("en", "fr-FR"), "en");
  assert.equal(preferredLanguage("auto", "de"), "en");
});

test("signatures follow the language of the file", () => {
  const symbol = {
    file: "a.py", kind: "function", return_type: "int",
    parameters: [{ name: "a", type: "int", optional: true, rest: false, has_default: true }, { name: "*b", type: null, optional: false, rest: true, has_default: false }],
  } as Parameters<typeof signatureOf>[0];
  assert.equal(signatureOf(symbol), "(a: int = ..., *b) -> int");
  assert.equal(signatureOf({ ...symbol, file: "a.ts", parameters: [symbol.parameters![0]!] }), "(a?: int): int");
});

test("dates are relative only when recent", () => {
  const now = new Date("2026-12-20T15:00:00");
  assert.equal(when("2026-12-20T14:59:50", now), "Just now");
  assert.equal(when("2026-12-20T14:48:00", now), "12 min ago");
  assert.equal(when("2026-12-20T09:05:00", now), "Today, 09:05");
  assert.equal(when("2026-12-18T09:05:00", now), "18 Dec, 09:05");
});

test("failures are always a sentence", () => {
  assert.equal(failureText({ detail: "No." }), "No.");
  assert.equal(failureText({ detail: [{ loc: ["body", "kind"], msg: "Field required" }] }), "kind: Field required");
  assert.match(failureText(null), /local server failed/);
});

test("each step of distance is a column, and every component hangs from what leads to it", () => {
  const first = edge("b.ts#g", "a.ts#f");
  const graph = buildImpactGraph(
    ["a.ts#f"],
    [affected("b.ts#g", first), affected("c.ts#h", first, edge("c.ts#h", "b.ts#g", "potential"))],
    new Set(["b.ts#g"]),
  );
  assert.deepEqual(graph.nodes.map((n) => [n.id, n.role, n.x, n.potential, n.breaks]), [
    ["a.ts#f", "target", 0, false, false],
    ["b.ts#g", "component", 290, false, true],
    ["c.ts#h", "component", 580, true, false],
  ]);
  assert.deepEqual(graph.edges.map((e) => [e.source, e.target, e.potential]), [
    ["a.ts#f", "b.ts#g", false],
    ["b.ts#g", "c.ts#h", true],
  ]);
});

test("tests are grouped by file", () => {
  const tests = ["one", "two"].map((t) => affected(`a.test.ts#test:${t}`, edge(`a.test.ts#test:${t}`, "a.ts#f")));
  const graph = buildImpactGraph(["a.ts#f"], tests, new Set());
  assert.deepEqual(graph.nodes.slice(1).map((n) => [n.label, n.detail, n.role]), [["a.test.ts", "2 tests", "tests"]]);
});

test("what a test declares belongs to the test", () => {
  const inner = affected("a.test.ts#test:one>Actual", edge("a.test.ts#test:one>Actual", "a.ts#f"));
  const graph = buildImpactGraph(["a.ts#f"], [{ ...inner, is_test: false }, affected("a.test.ts#test:one", edge("a.test.ts#test:one", "a.ts#f"))], new Set());
  assert.deepEqual(graph.nodes.slice(1).map((n) => n.detail), ["1 test"]);
});

test("a class keeps the users of its members", () => {
  const graph = buildImpactGraph(["a.ts#A"], [affected("b.ts#g", edge("b.ts#g", "a.ts#A.save"))], new Set());
  assert.equal(graph.edges[0]?.source, "a.ts#A");
});

test("large impacts are cut from the farthest, and say how much is hidden", () => {
  const many = Array.from({ length: 80 }, (_, i) => affected(`b.ts#u${i}`, edge(`b.ts#u${i}`, "a.ts#f")));
  const graph = buildImpactGraph(["a.ts#f"], many, new Set(), 20);
  assert.equal(graph.nodes.length, 20);
  assert.equal(graph.hidden, 61);
  const places = new Set(graph.nodes.map((n) => `${n.x},${n.y}`));
  assert.equal(places.size, 20, "no two nodes overlap");
});
