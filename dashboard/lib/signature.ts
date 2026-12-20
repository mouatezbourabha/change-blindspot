import type { components } from "./api-types.ts";

type Symbol = components["schemas"]["Symbol"];

export const isCallable = (s: Symbol): boolean =>
  ["function", "method", "constructor", "getter", "setter"].includes(s.kind);

/** The signature of a function, in the syntax of its language. */
export function signatureOf(s: Symbol): string {
  const python = s.file.endsWith(".py");
  const parameters = (s.parameters ?? []).map((p) => {
    if (python) {
      const value = p.has_default ? (p.type ? " = ..." : "=...") : "";
      return `${p.name}${p.type ? `: ${p.type}` : ""}${value}`;
    }
    return `${p.rest ? "..." : ""}${p.name}${p.optional ? "?" : ""}${p.type ? `: ${p.type}` : ""}`;
  });
  const result = s.return_type && s.kind !== "constructor" ? `${python ? " -> " : ": "}${s.return_type}` : "";
  return `(${parameters.join(", ")})${result}`;
}
