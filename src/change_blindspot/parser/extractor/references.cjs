"use strict";
// Finds what each symbol uses, with the type checker. A target is recorded as the position
// of its declaration, and matched to a symbol once every file has been read: the files of a
// monorepo belong to several compiler programs, but positions are common to all of them.
const ts = require("typescript");

const K = ts.SyntaxKind;
// Globals of test runners. Without their type packages, the checker does not know them.
const TEST_GLOBALS = new Set([
  "after", "afterAll", "afterEach", "assert", "before", "beforeAll", "beforeEach", "context",
  "describe", "expect", "it", "jest", "suite", "test", "vi",
]);

const isWrapper = (n) =>
  ts.isParenthesizedExpression(n) || ts.isNonNullExpression(n) || ts.isAsExpression(n) ||
  ts.isSatisfiesExpression(n);

function extractReferences(sf, checker, repo, nodes, imports) {
  const references = [];
  const unresolved = [];
  const statusOf = new Map(imports.map((i) => [i.specifier, i.status]));
  const lineOf = (node) => sf.getLineAndCharacterOfPosition(node.getStart(sf)).line + 1;

  function keyOf(node) {
    const file = repo.scannedPath(node.getSourceFile().fileName);
    return file && declarationKey(file, node);
  }

  /** Keys of a declaration and of what contains it: a field leads to its class or type. */
  function keysOf(declaration) {
    if (ts.isSourceFile(declaration) || !repo.scannedPath(declaration.getSourceFile().fileName)) {
      return [];
    }
    let node = declaration;
    if (ts.isParameter(node)) {
      if (!ts.isParameterPropertyDeclaration(node, node.parent)) return [];
      node = node.parent.parent;
    }
    if (ts.isTypeParameterDeclaration(node)) return [];
    const keys = [];
    for (let n = node; n && !ts.isSourceFile(n); n = n.parent) {
      if (n !== node && (ts.isBlock(n) || ts.isModuleBlock(n) || (ts.isFunctionLike(n) && n.body))) {
        break;
      }
      keys.push(keyOf(n));
    }
    return keys;
  }

  const target = (symbol) =>
    symbol && symbol.flags & ts.SymbolFlags.Alias ? checker.getAliasedSymbol(symbol) : symbol;

  const isLocalVariable = (symbol) =>
    symbol.declarations.some(
      (d) =>
        d.getSourceFile() === sf &&
        (ts.isVariableDeclaration(d) || ts.isBindingElement(d) ||
          (ts.isParameter(d) && !ts.isParameterPropertyDeclaration(d, d.parent))) &&
        !nodes.has(d),
    );

  function record(source, relation, declarations, at) {
    for (const d of declarations ?? []) {
      const keys = keysOf(d);
      if (keys.length) references.push({ source, relation, keys, line: lineOf(at) });
    }
  }

  // --- Calls that cannot be resolved ---

  /** Where an untyped value comes from: the status of an import, or null. */
  function originOf(expression, depth = 0) {
    let node = expression;
    for (;;) {
      if (ts.isCallExpression(node) && ts.isIdentifier(node.expression) &&
          node.expression.text === "require" && node.arguments[0] &&
          ts.isStringLiteralLike(node.arguments[0])) {
        return statusOf.get(node.arguments[0].text) ?? null;
      }
      if (ts.isPropertyAccessExpression(node) || ts.isElementAccessExpression(node) ||
          ts.isCallExpression(node) || ts.isNewExpression(node) || ts.isAwaitExpression(node) ||
          ts.isTaggedTemplateExpression(node) || isWrapper(node)) {
        node = node.expression ?? node.tag;
      } else break;
    }
    if (!ts.isIdentifier(node) || depth > 5) return null;
    const symbol = checker.getSymbolAtLocation(node);
    if (!symbol?.declarations) return TEST_GLOBALS.has(node.text) ? "external" : null;
    for (let d of symbol.declarations) {
      while (ts.isBindingElement(d) || ts.isBindingName(d)) d = d.parent;
      if (ts.isVariableDeclaration(d)) {
        return d.initializer ? originOf(d.initializer, depth + 1) : null;
      }
      for (let n = d; n; n = n.parent) {
        if (ts.isImportDeclaration(n)) return statusOf.get(n.moduleSpecifier.text) ?? null;
      }
    }
    return null;
  }

  function recordUnresolved(source, callee, name) {
    const origin = originOf(callee);
    // `require` itself is handled as an import.
    if (origin === "external" || (ts.isIdentifier(callee) && name === "require")) return;
    const reason =
      origin === "unresolved" || origin === "excluded" ||
        (origin === "internal" && ts.isIdentifier(callee)) ? "unresolved_import"
      : ts.isIdentifier(callee) ? "unknown_name"
      : "untyped_receiver";
    unresolved.push({ source, name, reason, line: lineOf(callee) });
  }

  // --- Uses ---

  /** The expression `node` names, if that expression is called: `f` in `f()`, `a.f` in `a.f()`. */
  function calleeOf(node) {
    let e = node;
    const p = node.parent;
    if (ts.isPropertyAccessExpression(p) && p.name === node) e = p;
    else if (ts.isElementAccessExpression(p) && p.argumentExpression === node) e = p;
    while (isWrapper(e.parent)) e = e.parent;
    const c = e.parent;
    const called =
      ((ts.isCallExpression(c) || ts.isNewExpression(c) || ts.isDecorator(c)) && c.expression === e) ||
      (ts.isTaggedTemplateExpression(c) && c.tag === e);
    return called ? { callee: e, call: c } : null;
  }

  function relationOf(node) {
    for (let n = node; n.parent; n = n.parent) {
      const p = n.parent;
      if (ts.isImportClause(p) || ts.isImportSpecifier(p)) return "imports";
      if (ts.isExportSpecifier(p) || ts.isExportAssignment(p)) return "reexports";
      if (ts.isExpressionWithTypeArguments(p) && ts.isHeritageClause(p.parent)) {
        if (p.expression !== n) return "uses_type";
        return p.parent.token === K.ImplementsKeyword ? "implements" : "extends";
      }
      if (!ts.isPropertyAccessExpression(p) && !ts.isQualifiedName(p)) break;
      // Only the last name of `ns.Base` designates the base class.
      if (p.expression === n || p.left === n) break;
    }
    const p = node.parent;
    if ((ts.isJsxOpeningLikeElement(p) && p.tagName === node) ||
        (ts.isPropertyAccessExpression(p) && p.name === node && ts.isJsxOpeningLikeElement(p.parent) &&
          p.parent.tagName === p)) {
      return "renders";
    }
    return ts.isPartOfTypeNode(node) || ts.isPartOfTypeQuery(node) ? "uses_type" : "references";
  }

  /** True for the name being declared, as opposed to a name being used. */
  function isDeclaredName(node) {
    const p = node.parent;
    if (p.name !== node) return p.propertyName === node && ts.isImportSpecifier(p);
    return !(
      ts.isPropertyAccessExpression(p) || ts.isShorthandPropertyAssignment(p) ||
      ts.isImportSpecifier(p) || ts.isImportClause(p) || ts.isExportSpecifier(p) ||
      ts.isMetaProperty(p)
    );
  }

  function visitName(node, source) {
    const p = node.parent;
    if (ts.isJsxClosingElement(p) || ts.isLabeledStatement(p) || ts.isBreakOrContinueStatement(p)) {
      return;
    }
    if (isDeclaredName(node)) return;
    const found = ts.isShorthandPropertyAssignment(p)
      ? checker.getShorthandAssignmentValueSymbol(p)
      : checker.getSymbolAtLocation(node);
    const symbol = target(found);
    const relation = relationOf(node);
    if (relation === "imports" || relation === "reexports") {
      return record(null, relation, symbol?.declarations, node);
    }
    const used = calleeOf(node);
    if (!used) return record(source, relation, symbol?.declarations, node);

    const { callee, call } = used;
    const isNew = ts.isNewExpression(call);
    // Resolving a signature is slow, so it is done only where it adds something.
    const signatureOf = () =>
      ts.isDecorator(call) ? undefined : checker.getResolvedSignature(call)?.declaration;
    if (isNew) {
      const d = signatureOf();
      if (d && ts.isConstructorDeclaration(d)) record(source, "calls", [d], node);
    }
    if (!symbol?.declarations?.length) return recordUnresolved(source, callee, node.text);
    if (isLocalVariable(symbol)) {
      // `const { save } = repository; save()`: the type still knows the method.
      const d = signatureOf();
      if (d && (d.body || ts.isMethodSignature(d)) && !ts.isConstructorDeclaration(d)) {
        record(source, "calls", [ts.isVariableDeclaration(d.parent) ? d.parent : d], node);
      }
      return;
    }
    record(source, isNew ? "instantiates" : "calls", symbol.declarations, node);
  }

  /** `const { a, b: c } = value` reads the properties `a` and `b`. */
  function visitBinding(element, source) {
    if (!ts.isObjectBindingPattern(element.parent) || element.dotDotDotToken) return;
    const name = element.propertyName ?? element.name;
    if (!ts.isIdentifier(name)) return;
    const property = checker.getTypeAtLocation(element.parent).getProperty(name.text);
    const isImport = isRequire(element.parent.parent.initializer);
    record(
      isImport ? null : source, isImport ? "imports" : "references",
      target(property)?.declarations, element,
    );
  }

  /** Links members to those they override or implement in direct base types. */
  function visitHierarchy(node) {
    let bases = [];
    if (ts.isClassLike(node) || ts.isInterfaceDeclaration(node)) {
      bases = (node.heritageClauses ?? []).flatMap((c) => c.types).map(checker.getTypeAtLocation);
    } else if (ts.isObjectLiteralExpression(node)) {
      const type = checker.getContextualType(node);
      if (type) bases = [type];
    }
    if (!bases.length) return;
    for (const member of node.members ?? node.properties) {
      const symbol = nodes.get(member);
      if (!symbol || !member.name || ts.isConstructorDeclaration(member)) continue;
      const name = checker.getSymbolAtLocation(member.name)?.getName();
      if (!name) continue;
      for (const base of bases) {
        const property = checker.getPropertyOfType(checker.getNonNullableType(base), name);
        record(symbol, "overrides", property?.declarations?.filter((d) => d !== member), member);
      }
    }
  }

  const isRequire = (n) =>
    !!n && ts.isCallExpression(n) && ts.isIdentifier(n.expression) && n.expression.text === "require";

  (function visit(node, source) {
    const current = nodes.get(node) ?? source;
    if (ts.isIdentifier(node) || ts.isPrivateIdentifier(node)) visitName(node, current);
    else if (ts.isStringLiteralLike(node) && ts.isElementAccessExpression(node.parent) &&
             node.parent.argumentExpression === node) {
      visitName(node, current);
    } else if (ts.isBindingElement(node)) visitBinding(node, current);
    else if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && isRequire(node.initializer)) {
      // `const View = require("./view")`, where the module exports one value.
      record(null, "imports", target(checker.getSymbolAtLocation(node.name))?.declarations, node);
    } else if (ts.isCallExpression(node)) {
      const callee = node.expression;
      if (callee.kind === K.SuperKeyword) {
        const d = checker.getResolvedSignature(node)?.declaration;
        if (d) record(current, "calls", [d], node);
      } else if (ts.isElementAccessExpression(callee) &&
                 !ts.isStringLiteralLike(callee.argumentExpression)) {
        unresolved.push({
          source: current, name: null, reason: "computed_member", line: lineOf(node),
        });
      }
    } else visitHierarchy(node);
    ts.forEachChild(node, (child) => visit(child, current));
  })(sf, null);

  return { references, unresolved };
}

const declarationKey = (file, node) => `${file}:${node.pos}:${node.end}`;

/**
 * Turns recorded positions into symbol identifiers and groups repeated uses.
 * `ids` maps declaration keys to `{ id }`, where identifiers include the file.
 */
function linkReferences(file, references, ids) {
  const edges = new Map();
  for (const r of references) {
    const index = r.keys.findIndex((k) => ids.has(k));
    if (index === -1) continue;
    const { id } = ids.get(r.keys[index]);
    const source = r.source ? `${file}#${r.source.id}` : file;
    // Calling a field of a class uses the class. It does not call it.
    const relation =
      index > 0 && ["calls", "overrides", "instantiates"].includes(r.relation)
        ? "references" : r.relation;
    if (id === source) continue;
    const sameFile = id.startsWith(`${file}#`);
    if (sameFile && (relation === "imports" || relation === "reexports")) continue;
    // A method that reads a field of its own class does not depend on anything else.
    if (r.source && sameFile && ["references", "uses_type"].includes(relation)) {
      let owner = r.source.parent;
      while (owner && `${file}#${owner.id}` !== id) owner = owner.parent;
      if (owner) continue;
    }
    const key = `${source}\n${relation}\n${id}`;
    if (!edges.has(key)) edges.set(key, { source, target: id, relation, lines: new Set() });
    edges.get(key).lines.add(r.line);
  }
  return [...edges.values()].map((e) => ({ ...e, lines: [...e.lines].sort((a, b) => a - b) }));
}

module.exports = { declarationKey, extractReferences, linkReferences };
