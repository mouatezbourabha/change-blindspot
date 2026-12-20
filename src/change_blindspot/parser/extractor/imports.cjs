"use strict";
// Extracts and resolves the imports of one source file.
const { isBuiltin } = require("node:module");
const path = require("node:path");
const ts = require("typescript");

const CODE = /\.[cm]?[jt]sx?$/;
// Provided by a runtime or a registry rather than by package.json.
const RUNTIME_SCHEME = /^(bun|cloudflare|https?|jsr|node|npm):/;
const DEPENDENCY_FIELDS = [
  "dependencies", "devDependencies", "peerDependencies", "optionalDependencies",
];

/** Returns a function telling whether a package.json at or above a file declares a package. */
function createPackageIndex(repo) {
  const cache = new Map();
  function declaredIn(dir) {
    if (!cache.has(dir)) {
      const names = new Set();
      cache.set(dir, names);
      try {
        const text = repo.configHost.readFile(repo.absolute(path.posix.join(dir, "package.json")));
        const json = text ? JSON.parse(text) : {};
        if (typeof json.name === "string") names.add(json.name);
        for (const field of DEPENDENCY_FIELDS) {
          for (const name of Object.keys(json[field] ?? {})) names.add(name);
        }
      } catch {
        // An invalid package.json declares nothing.
      }
    }
    return cache.get(dir);
  }
  return (file, specifier) => {
    const name = specifier.split("/").slice(0, specifier.startsWith("@") ? 2 : 1).join("/");
    const types = `@types/${name.startsWith("@") ? name.slice(1).replace("/", "__") : name}`;
    for (let dir = path.posix.dirname(file); ; dir = path.posix.dirname(dir)) {
      const names = declaredIn(dir);
      if (names.has(name) || names.has(types)) return true;
      if (dir === ".") return false;
    }
  };
}

function extractImports(sf, file, { repo, program, host, cache, isDeclared }) {
  const imports = [];
  const options = program.getCompilerOptions();

  function classify(literal) {
    const specifier = literal.text;
    if (isBuiltin(specifier) || RUNTIME_SCHEME.test(specifier)) return { status: "external" };
    const { resolvedModule } = ts.resolveModuleName(
      specifier, sf.fileName, options, host, cache, undefined,
      ts.getModeForUsageLocation(sf, literal, options),
    );
    if (resolvedModule) {
      const scanned = repo.scannedPath(resolvedModule.resolvedFileName);
      if (scanned) return { status: "internal", target: scanned };
      const target = repo.relative(resolvedModule.resolvedFileName);
      if (target === null || /(^|\/)node_modules\//.test(target)) return { status: "external" };
      return { status: "excluded", target };
    }
    if (/^\.\.?(\/|$)/.test(specifier)) {
      const bare = specifier.replace(/[?#].*$/, "");
      const candidate = path.posix.join(path.posix.dirname(sf.fileName), bare);
      if (repo.exists(candidate)) {
        return { status: CODE.test(bare) ? "excluded" : "asset", target: repo.relative(candidate) };
      }
      return { status: "unresolved", reason: "file_not_found" };
    }
    if (isDeclared(file, specifier)) return { status: "external" };
    return { status: "unresolved", reason: "module_not_found" };
  }

  function add(node, kind, argument, names = [], typeOnly = false) {
    const known = ts.isStringLiteralLike(argument);
    imports.push({
      line: sf.getLineAndCharacterOfPosition(node.getStart(sf)).line + 1,
      kind,
      specifier: known ? argument.text : null,
      names,
      type_only: typeOnly,
      ...(known ? classify(argument) : { status: "unresolved", reason: "computed_specifier" }),
    });
  }

  const elementNames = (elements, typeOnly) =>
    elements.map((e) => ({
      imported: (e.propertyName ?? e.name).text,
      local: e.name.text,
      type_only: typeOnly || e.isTypeOnly,
    }));

  function clauseNames(clause) {
    if (!clause) return [];
    const typeOnly = clause.isTypeOnly;
    const names = [];
    if (clause.name) names.push({ imported: "default", local: clause.name.text, type_only: typeOnly });
    const bindings = clause.namedBindings;
    if (bindings && ts.isNamespaceImport(bindings)) {
      names.push({ imported: "*", local: bindings.name.text, type_only: typeOnly });
    } else if (bindings) {
      names.push(...elementNames(bindings.elements, typeOnly));
    }
    return names;
  }

  /** `const x = require(...)` and `const { a, b: c } = require(...)`. */
  function requireNames(call) {
    const d = call.parent;
    if (!ts.isVariableDeclaration(d)) return [];
    if (ts.isIdentifier(d.name)) return [{ imported: "*", local: d.name.text }];
    if (!ts.isObjectBindingPattern(d.name)) return [];
    return d.name.elements
      .filter((e) => ts.isIdentifier(e.name) && !e.dotDotDotToken)
      .map((e) => ({ imported: (e.propertyName ?? e.name).getText(sf), local: e.name.text }));
  }

  (function visit(node) {
    if (ts.isImportDeclaration(node)) {
      const typeOnly = !!node.importClause?.isTypeOnly;
      add(node, "static", node.moduleSpecifier, clauseNames(node.importClause), typeOnly);
    } else if (ts.isExportDeclaration(node) && node.moduleSpecifier) {
      const clause = node.exportClause;
      const names = !clause || ts.isNamespaceExport(clause)
        ? [{ imported: "*", local: clause ? clause.name.text : "*", type_only: node.isTypeOnly }]
        : elementNames(clause.elements, node.isTypeOnly);
      add(node, "reexport", node.moduleSpecifier, names, node.isTypeOnly);
    } else if (
      ts.isImportEqualsDeclaration(node) && ts.isExternalModuleReference(node.moduleReference)
    ) {
      const names = [{ imported: "*", local: node.name.text, type_only: node.isTypeOnly }];
      add(node, "require", node.moduleReference.expression, names, node.isTypeOnly);
    } else if (ts.isImportTypeNode(node) && ts.isLiteralTypeNode(node.argument)) {
      add(node, "type", node.argument.literal, [], true);
    } else if (ts.isCallExpression(node) && node.arguments.length > 0) {
      const callee = node.expression;
      if (callee.kind === ts.SyntaxKind.ImportKeyword) {
        add(node, "dynamic", node.arguments[0]);
      } else if (
        ts.isIdentifier(callee) && callee.text === "require" && node.arguments.length === 1
      ) {
        add(node, "require", node.arguments[0], requireNames(node));
      }
    }
    ts.forEachChild(node, visit);
  })(sf);
  return imports;
}

module.exports = { createPackageIndex, extractImports };
