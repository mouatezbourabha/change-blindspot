"use strict";
// Protocol: one JSON request on stdin, one JSON response on stdout. The request holds { root, files }
// and, optionally, an overlay (a version to read instead of the disk) or a simulation.
const fs = require("node:fs");
const ts = require("typescript");
const { createRepository } = require("./host.cjs");
const { createPackageIndex, extractImports } = require("./imports.cjs");
const { groupByProject } = require("./projects.cjs");
const {
  declarationKey, extractReferences, linkReferences,
} = require("./references.cjs");
const { hashSymbols } = require("./hashes.cjs");
const { simulate } = require("./simulate.cjs");
const { extractSymbols } = require("./symbols.cjs");

function main() {
  const request = JSON.parse(fs.readFileSync(0, "utf8"));
  // TypeScript has its own translations, next to the compiler.
  if (request.language === "fr") ts.validateLocaleAndSetLanguage("fr", ts.sys);
  const repo = createRepository(request.root, request.files, request.overlay);
  const isDeclared = createPackageIndex(repo);
  const files = [];
  const declarations = new Map();
  const warnings = [];
  const warn = (code, message) => warnings.push({ code, message });

  const groups = groupByProject(repo, request.files, warn);
  if (request.simulation) return simulate(repo, groups, request.simulation);
  for (const group of groups) {
    const host = repo.compilerHost(group.options);
    const rootNames = [...group.files.map(repo.absolute), ...group.ambient];
    const program = ts.createProgram(rootNames, group.options, host);
    const checker = program.getTypeChecker();
    const cache = ts.createModuleResolutionCache(
      repo.root, host.getCanonicalFileName, group.options,
    );
    for (const path of group.files) {
      const sf = program.getSourceFile(repo.absolute(path));
      if (!sf) {
        warn("not_parsed", `${path}: the compiler could not load this file.`);
        continue;
      }
      const { symbols, exports, nodes } = extractSymbols(sf, checker);
      const imports = extractImports(sf, path, { repo, program, host, cache, isDeclared });
      const codeHash = hashSymbols(sf, symbols, nodes);
      const { references, unresolved } = extractReferences(sf, checker, repo, nodes, imports);
      for (const [node, symbol] of nodes) {
        declarations.set(declarationKey(path, node), { id: `${path}#${symbol.id}` });
      }
      files.push({
        path,
        tsconfig: group.tsconfig,
        code_hash: codeHash,
        parse_errors: program.getSyntacticDiagnostics(sf).map((d) => ({
          line: sf.getLineAndCharacterOfPosition(d.start ?? 0).line + 1,
          message: ts.flattenDiagnosticMessageText(d.messageText, " "),
        })),
        symbols: symbols.map(({ parent, separator, node, ...s }) => ({
          ...s,
          parent_id: parent?.id ?? null,
          return_type: s.return_type ? repo.scrub(s.return_type) : null,
        })),
        exports: exports.map(({ symbol, nodes: _, ...e }) => ({ ...e, symbol_id: symbol?.id ?? null })),
        imports,
        references,
        unresolved_calls: unresolved.map(({ source, ...u }) => ({
          ...u,
          source: source ? `${path}#${source.id}` : path,
        })),
      });
    }
  }
  for (const file of files) {
    file.dependencies = linkReferences(file.path, file.references, declarations);
    delete file.references;
  }
  return { typescript: ts.version, files, warnings };
}

fs.writeFileSync(1, JSON.stringify(main()));
