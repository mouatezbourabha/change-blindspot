"use strict";
// Extracts declarations and exports from one source file.
const ts = require("typescript");

const K = ts.SyntaxKind;
const TYPE_KINDS = new Set(["interface", "type_alias"]);
// When siblings share a name, the first kind in this list keeps the plain identifier.
const PRIORITY = [
  "class", "function", "variable", "enum", "method", "getter", "setter", "constructor",
  "test", "interface", "type_alias", "namespace",
];

const TEST_CASE = new Set(["it", "test"]);
const TEST_SUITE = new Set(["describe", "suite", "context"]);

const squash = (text) => text.replace(/\s+/g, " ").trim();
const has = (node, kind) => (node.modifiers ?? []).some((m) => m.kind === kind);
const isFunctionValue = (n) => !!n && (ts.isArrowFunction(n) || ts.isFunctionExpression(n));
const isAssignment = (n) =>
  ts.isBinaryExpression(n) && n.operatorToken.kind === K.EqualsToken;

/** Strips parentheses, `as`, `satisfies`, `!` and `<T>` around an expression. */
function unwrap(node) {
  while (
    node &&
    (ts.isParenthesizedExpression(node) || ts.isAsExpression(node) ||
      ts.isSatisfiesExpression(node) || ts.isNonNullExpression(node) ||
      ts.isTypeAssertionExpression(node))
  ) {
    node = node.expression;
  }
  return node;
}

/** For `module.exports`, `module.exports.x` and `exports.x`: "" or the name. Otherwise null. */
function commonJsName(node) {
  const isModuleExports = (n) =>
    ts.isPropertyAccessExpression(n) && ts.isIdentifier(n.expression) &&
    n.expression.text === "module" && n.name.text === "exports";
  if (isModuleExports(node)) return "";
  if (!ts.isPropertyAccessExpression(node)) return null;
  const base = node.expression;
  return isModuleExports(base) || (ts.isIdentifier(base) && base.text === "exports")
    ? node.name.text
    : null;
}

const isRequireCall = (n) =>
  !!n && ts.isCallExpression(n) && ts.isIdentifier(n.expression) &&
  n.expression.text === "require" && n.arguments.length === 1;

/** Splits `a = module.exports = value` into the CommonJS names and the final value. */
function splitAssignments(node) {
  const names = [];
  let value = node;
  while (value && isAssignment(value)) {
    const name = commonJsName(value.left);
    if (name !== null) names.push(name);
    value = value.right;
  }
  return { names, value };
}

/** The title and callback of `it("title", fn)`, `describe.only(...)` or `test.each(...)(...)`. */
function testCall(node) {
  if (!ts.isCallExpression(node) || node.arguments.length < 2) return null;
  const [title, ...rest] = node.arguments;
  const callback = rest.find(isFunctionValue);
  if (!ts.isStringLiteralLike(title) || !callback) return null;
  let callee = node.expression;
  while (ts.isCallExpression(callee) || ts.isPropertyAccessExpression(callee) ||
         ts.isTaggedTemplateExpression(callee)) {
    callee = ts.isTaggedTemplateExpression(callee) ? callee.tag : callee.expression;
  }
  if (!ts.isIdentifier(callee)) return null;
  const isCase = TEST_CASE.has(callee.text);
  return isCase || TEST_SUITE.has(callee.text)
    ? { callee, isCase, title: squash(title.text).slice(0, 200), callback }
    : null;
}

function extractSymbols(sf, checker) {
  const symbols = [];
  // Every syntax node that declares a symbol, for references to find their way back.
  const nodes = new Map();
  const overloadSignatures = new Map();
  const exports = [];
  const line = (pos) => sf.getLineAndCharacterOfPosition(pos).line + 1;
  const mayBeCommonJs = /\.(c?js|jsx)$/.test(sf.fileName);

  // --- Types and signatures ---

  function returnTypeOf(fn) {
    if (ts.isConstructorDeclaration(fn) || ts.isSetAccessorDeclaration(fn)) return {};
    const declared = fn.type ?? ts.getJSDocReturnType(fn);
    if (declared) {
      return { return_type: squash(declared.getText(sf)), return_type_source: "declared" };
    }
    try {
      const signature = checker.getSignatureFromDeclaration(fn);
      // Literal types are widened so that constant values do not end up in the result.
      const type = signature && checker.getBaseTypeOfLiteralType(signature.getReturnType());
      // `any` mostly means "a type was missing": report nothing rather than something false.
      if (!type || type.flags & ts.TypeFlags.Any) return {};
      const text = checker.typeToString(
        type, fn, ts.TypeFormatFlags.UseAliasDefinedOutsideCurrentScope,
      );
      return { return_type: squash(text), return_type_source: "inferred" };
    } catch {
      return {};
    }
  }

  function functionInfo(fn) {
    return {
      parameters: fn.parameters.map((p) => {
        const type = p.type ?? ts.getJSDocType(p);
        return {
          name: squash(p.name.getText(sf)),
          type: type ? squash(type.getText(sf)) : null,
          optional: !!p.questionToken || !!p.initializer,
          rest: !!p.dotDotDotToken,
          has_default: !!p.initializer,
        };
      }),
      ...returnTypeOf(fn),
      is_async: has(fn, K.AsyncKeyword),
      is_abstract: !fn.body,
    };
  }

  function heritage(node) {
    const names = (token) =>
      (node.heritageClauses ?? [])
        .filter((c) => c.token === token)
        .flatMap((c) => c.types.map((t) => squash(t.getText(sf))));
    return { extends: names(K.ExtendsKeyword), implements: names(K.ImplementsKeyword) };
  }

  function nameOf(node) {
    const { name } = node;
    if (ts.isStringLiteral(name) || ts.isNumericLiteral(name)) return name.text;
    return squash(name.getText(sf)).slice(0, 120);
  }

  // --- Recording ---

  const inside = (symbol) => ({ parent: symbol, separator: ">", local: true });
  const memberOf = (symbol, context) => ({ parent: symbol, separator: ".", local: context.local });
  const nested = (context) => ({ ...context, separator: ">", local: true });

  function add(name, kind, node, context, extra = {}) {
    const symbol = {
      name,
      kind,
      node,
      start_line: line(node.getStart(sf)),
      end_line: line(node.getEnd()),
      parent: context.parent,
      separator: context.separator,
      is_local: context.local,
      export_names: [],
      ...extra,
    };
    symbols.push(symbol);
    return declare(symbol, node);
  }

  function declare(symbol, ...declarations) {
    for (const d of declarations) if (d && !nodes.has(d)) nodes.set(d, symbol);
    return symbol;
  }

  function addExport(name, node, fields) {
    exports.push({ name, line: line(node.getStart(sf)), nodes: [node], ...fields });
  }

  function exportFromModifiers(node, symbol) {
    if (!has(node, K.ExportKeyword) || symbol.parent) return;
    addExport(has(node, K.DefaultKeyword) ? "default" : symbol.name, node, {
      symbol, local_name: symbol.name, type_only: TYPE_KINDS.has(symbol.kind),
    });
  }

  // --- Functions, classes and values ---

  /** Maps a bodyless signature that precedes an implementation to -1, others to a count. */
  function overloadsIn(nodes) {
    const pending = new Map();
    const result = new Map();
    for (const n of nodes) {
      if (
        !ts.isFunctionDeclaration(n) && !ts.isMethodDeclaration(n) &&
        !ts.isConstructorDeclaration(n)
      ) {
        continue;
      }
      const ambient =
        sf.isDeclarationFile || has(n, K.AbstractKeyword) || !!n.questionToken ||
        (n.flags & ts.NodeFlags.Ambient) !== 0;
      const key = n.name ? n.name.getText(sf) : "";
      if (n.body) {
        const signatures = pending.get(key) ?? [];
        result.set(n, signatures.length);
        overloadSignatures.set(n, signatures);
        pending.delete(key);
      } else if (!ambient) {
        pending.set(key, [...(pending.get(key) ?? []), n]);
        result.set(n, -1);
      }
    }
    return result;
  }

  function visitAll(nodes, context) {
    const overloads = overloadsIn(nodes);
    for (const node of nodes) {
      const count = overloads.get(node) ?? 0;
      if (count !== -1) visit(node, context, count);
    }
  }

  function addFunction(name, kind, node, fn, context, extra) {
    const symbol = add(name, kind, node, context, { ...functionInfo(fn), ...extra });
    declare(symbol, fn, ...(overloadSignatures.get(node) ?? []));
    for (const p of fn.parameters) visit(p, inside(symbol));
    if (fn.body && ts.isBlock(fn.body)) visitAll(fn.body.statements, inside(symbol));
    else if (fn.body) visit(fn.body, inside(symbol));
    return symbol;
  }

  function addClass(name, node, cls, context) {
    const symbol = add(name, "class", node, context, {
      ...heritage(cls),
      is_abstract: has(cls, K.AbstractKeyword),
    });
    declare(symbol, cls);
    const members = memberOf(symbol, context);
    const overloads = overloadsIn(cls.members);
    for (const m of cls.members) {
      const count = overloads.get(m) ?? 0;
      if (count === -1) continue;
      const extra = { is_static: has(m, K.StaticKeyword), overloads: count };
      const value = ts.isPropertyDeclaration(m) ? unwrap(m.initializer) : undefined;
      if (ts.isConstructorDeclaration(m)) {
        addFunction("constructor", "constructor", m, m, members, extra);
      } else if (ts.isMethodDeclaration(m)) {
        addFunction(nameOf(m), "method", m, m, members, extra);
      } else if (ts.isGetAccessorDeclaration(m)) {
        addFunction(nameOf(m), "getter", m, m, members, extra);
      } else if (ts.isSetAccessorDeclaration(m)) {
        addFunction(nameOf(m), "setter", m, m, members, extra);
      } else if (isFunctionValue(value)) {
        addFunction(nameOf(m), "method", m, value, members, extra);
      } else {
        ts.forEachChild(m, (child) => visit(child, inside(symbol)));
      }
    }
    return symbol;
  }

  function addObjectMembers(object, symbol, context) {
    const members = memberOf(symbol, context);
    for (const p of object.properties) {
      const value = ts.isPropertyAssignment(p) ? unwrap(p.initializer) : undefined;
      if (ts.isMethodDeclaration(p)) addFunction(nameOf(p), "method", p, p, members);
      else if (ts.isGetAccessorDeclaration(p)) addFunction(nameOf(p), "getter", p, p, members);
      else if (ts.isSetAccessorDeclaration(p)) addFunction(nameOf(p), "setter", p, p, members);
      else if (isFunctionValue(value)) addFunction(nameOf(p), "method", p, value, members);
      else ts.forEachChild(p, (child) => visit(child, inside(symbol)));
    }
  }

  /** Declares `name` with the kind its value deserves. */
  function addValue(name, node, value, context) {
    const inner = unwrap(value);
    if (isFunctionValue(inner)) return addFunction(name, "function", node, inner, context);
    if (inner && ts.isClassExpression(inner)) return addClass(name, node, inner, context);
    const symbol = add(name, "variable", node, context);
    if (inner && ts.isObjectLiteralExpression(inner)) addObjectMembers(inner, symbol, context);
    else if (inner) visit(inner, inside(symbol));
    return symbol;
  }

  function bindingNames(name) {
    return name.elements.flatMap((e) => {
      if (!ts.isBindingElement(e)) return [];
      return ts.isIdentifier(e.name) ? [e] : bindingNames(e.name);
    });
  }

  function visitVariables(statement, context) {
    const { declarations } = statement.declarationList;
    for (const d of declarations) {
      // A lone declaration spans its whole statement, `export const` included.
      const node = declarations.length === 1 ? statement : d;
      const { names, value } = splitAssignments(d.initializer);
      const inner = unwrap(value);
      // `const fs = require("fs")` is an import, not a declaration.
      if (isRequireCall(inner) && !has(statement, K.ExportKeyword) && !names.length) continue;
      const callable = isFunctionValue(inner) || (!!inner && ts.isClassExpression(inner));
      if (ts.isIdentifier(d.name) && (callable || !context.local)) {
        const symbol = declare(addValue(d.name.text, node, value, context), d);
        exportFromModifiers(statement, symbol);
        if (mayBeCommonJs && !context.local) {
          for (const name of names) {
            addExport(name || "default", node, { symbol, local_name: symbol.name });
          }
        }
        continue;
      }
      if (!context.local && !ts.isIdentifier(d.name)) {
        for (const element of bindingNames(d.name)) {
          const symbol = add(element.name.text, "variable", node, context);
          exportFromModifiers(statement, declare(symbol, element, d));
        }
      }
      if (inner) visit(inner, nested(context));
    }
  }

  // --- Top-level assignments, common in JavaScript ---

  function visitCommonJsExport(node, context) {
    const { names, value } = splitAssignments(node);
    const inner = unwrap(value);
    if (names.length === 0 || !inner) return false;
    const publish = (at, fields) => {
      for (const name of names) addExport(name || "default", at, fields);
      for (let n = at; isAssignment(n); n = n.right) exports.at(-1).nodes.push(n, n.left);
    };
    if (ts.isIdentifier(inner)) {
      publish(node, { local_name: inner.text });
    } else if (names[0] === "" && ts.isObjectLiteralExpression(inner)) {
      for (const p of inner.properties) {
        if (ts.isShorthandPropertyAssignment(p)) {
          addExport(p.name.text, p, { local_name: p.name.text });
        } else if (ts.isPropertyAssignment(p) && ts.isIdentifier(p.initializer)) {
          addExport(nameOf(p), p, { local_name: p.initializer.text });
        } else if (ts.isPropertyAssignment(p)) {
          const symbol = addValue(nameOf(p), p, p.initializer, context);
          addExport(symbol.name, p, { symbol, local_name: symbol.name });
        } else if (ts.isMethodDeclaration(p)) {
          const symbol = addFunction(nameOf(p), "function", p, p, context);
          addExport(symbol.name, p, { symbol, local_name: symbol.name });
        } else {
          visit(p, nested(context));
        }
      }
    } else {
      const symbol = addValue(names[0] || "default", node, inner, context);
      publish(node, { symbol, local_name: symbol.name });
    }
    return true;
  }

  /** `owner.name = function` and `Owner.prototype.name = function`. */
  function visitMemberAssignment(node) {
    const { left } = node;
    const value = unwrap(node.right);
    if (!ts.isPropertyAccessExpression(left) || !isFunctionValue(value)) return false;
    let base = left.expression;
    if (ts.isPropertyAccessExpression(base) && base.name.text === "prototype") {
      base = base.expression;
    }
    if (!ts.isIdentifier(base)) return false;
    const owner = symbols.find(
      (s) => !s.parent && !s.is_local && s.name === base.text && !TYPE_KINDS.has(s.kind),
    );
    if (!owner) return false;
    const context = memberOf(owner, { local: false });
    declare(addFunction(left.name.text, "method", node, value, context), left);
    return true;
  }

  // --- Dispatch ---

  function visitInterface(node, context) {
    const symbol = add(node.name.text, "interface", node, context, heritage(node));
    const members = memberOf(symbol, context);
    for (const m of node.members) {
      const signature = ts.isMethodSignature(m) ? m
        : ts.isPropertySignature(m) && m.type && ts.isFunctionTypeNode(m.type) ? m.type
        : null;
      if (signature) add(nameOf(m), "method", m, members, functionInfo(signature));
    }
    exportFromModifiers(node, symbol);
  }

  function visitExportDeclaration(node) {
    const specifier = node.moduleSpecifier?.text ?? null;
    const clause = node.exportClause;
    if (!clause || ts.isNamespaceExport(clause)) {
      addExport(clause ? clause.name.text : "*", node, {
        local_name: "*", specifier, type_only: node.isTypeOnly,
      });
      return;
    }
    for (const e of clause.elements) {
      addExport(e.name.text, e, {
        local_name: (e.propertyName ?? e.name).text,
        specifier,
        type_only: node.isTypeOnly || e.isTypeOnly,
      });
    }
  }

  function visitExportAssignment(node, context) {
    const name = node.isExportEquals ? "export=" : "default";
    const value = unwrap(node.expression);
    if (ts.isIdentifier(value)) return addExport(name, node, { local_name: value.text });
    const symbol = addValue("default", node, value, context);
    addExport(name, node, { symbol, local_name: "default" });
  }

  function visitTest(node, context) {
    const test = testCall(node);
    if (!test) return false;
    const known = checker.getSymbolAtLocation(test.callee);
    const isOwn = known?.declarations?.some((d) => d.getSourceFile() === sf && ts.isFunctionLike(d));
    if (isOwn) return false;
    const suites = [...(context.suites ?? []), test.title];
    if (test.isCase) {
      const symbol = add(suites.join(" > "), "test", node, {
        parent: null, separator: "test:", local: true,
      });
      visitAll([test.callback.body], inside(symbol));
    } else {
      visit(test.callback.body, { ...nested(context), suites });
    }
    return true;
  }

  function visit(node, context, overloads = 0) {
    if (ts.isFunctionDeclaration(node)) {
      const name = node.name?.text ?? "default";
      const symbol = addFunction(name, "function", node, node, context, { overloads });
      exportFromModifiers(node, symbol);
    } else if (ts.isClassDeclaration(node)) {
      exportFromModifiers(node, addClass(node.name?.text ?? "default", node, node, context));
    } else if (ts.isClassExpression(node)) {
      // Not bound to a variable: `globalThis.Socket = class { ... }`.
      addClass(node.name?.text ?? "(anonymous class)", node, node, context);
    } else if (ts.isInterfaceDeclaration(node)) {
      visitInterface(node, context);
    } else if (ts.isTypeAliasDeclaration(node)) {
      exportFromModifiers(node, add(node.name.text, "type_alias", node, context));
    } else if (ts.isEnumDeclaration(node)) {
      exportFromModifiers(node, add(node.name.text, "enum", node, context));
    } else if (ts.isModuleDeclaration(node)) {
      const symbol = add(node.name.text, "namespace", node, context);
      exportFromModifiers(node, symbol);
      const members = memberOf(symbol, context);
      if (node.body && ts.isModuleBlock(node.body)) visitAll(node.body.statements, members);
      else if (node.body) visit(node.body, members);
    } else if (ts.isVariableStatement(node)) {
      visitVariables(node, context);
    } else if (ts.isExportAssignment(node)) {
      visitExportAssignment(node, context);
    } else if (ts.isExportDeclaration(node)) {
      visitExportDeclaration(node);
    } else if (
      ts.isExpressionStatement(node) && !context.local && !context.parent &&
      isAssignment(node.expression) &&
      ((mayBeCommonJs && visitCommonJsExport(node.expression, context)) ||
        visitMemberAssignment(node.expression))
    ) {
      // Handled by the condition.
    } else if (visitTest(node, context)) {
      // Handled by the condition.
    } else if (ts.isBlock(node) || ts.isCaseClause(node) || ts.isDefaultClause(node)) {
      visitAll(node.statements, nested(context));
    } else {
      ts.forEachChild(node, (child) => visit(child, nested(context)));
    }
  }

  visitAll(sf.statements, { parent: null, separator: "", local: false });
  linkExports(symbols, exports);
  assignIds(symbols);
  for (const e of exports) {
    if (e.symbol && !e.specifier) declare(e.symbol, ...e.nodes);
  }
  return { symbols, exports, nodes };
}

/** Attaches `export { a as b }`, `export default a` and CommonJS exports to local symbols. */
function linkExports(symbols, exports) {
  const top = new Map();
  for (const s of symbols) {
    if (s.parent || s.is_local) continue;
    if (!top.has(s.name)) top.set(s.name, []);
    top.get(s.name).push(s);
  }
  for (const e of exports) {
    if (e.specifier) continue;
    // A value and a type may share a name, and are then exported together.
    const targets = e.symbol ? [e.symbol] : (top.get(e.local_name) ?? []);
    for (const s of targets) if (!s.export_names.includes(e.name)) s.export_names.push(e.name);
    e.symbol ??= targets.find((s) => !TYPE_KINDS.has(s.kind)) ?? targets[0];
  }
}

/** Identifiers depend on names and kinds only, so that moving code does not change them. */
function assignIds(symbols) {
  const groups = new Map();
  for (const s of symbols) {
    if (!groups.has(s.parent)) groups.set(s.parent, new Map());
    const siblings = groups.get(s.parent);
    const key = s.separator + s.name;
    if (!siblings.has(key)) siblings.set(key, []);
    siblings.get(key).push(s);
  }
  (function assign(parent) {
    for (const [key, twins] of groups.get(parent) ?? []) {
      const base = (parent?.id ?? "") + key;
      const primary = Math.min(...twins.map((s) => PRIORITY.indexOf(s.kind)));
      const seen = new Map();
      for (const s of twins) {
        const n = (seen.get(s.kind) ?? 0) + 1;
        seen.set(s.kind, n);
        const kind = s.kind === PRIORITY[primary] ? "" : `:${s.kind}`;
        s.id = base + kind + (n > 1 ? `~${n}` : "");
        assign(s);
      }
    }
  })(null);
}

module.exports = { extractSymbols };
