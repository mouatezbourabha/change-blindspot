"use strict";
// Turns a hypothetical change into text edits of one file. Nothing is written: the edits are
// applied to a copy held in memory.
const ts = require("typescript");

const K = ts.SyntaxKind;

/** A request that makes no sense for this symbol. The message is shown to the user. */
class Unsupported extends Error {}

/** Parses text that must hold exactly one statement, so that it cannot smuggle in others. */
function parseSingle(text, what) {
  const sf = ts.createSourceFile("input.ts", text, ts.ScriptTarget.ESNext, true);
  if (sf.parseDiagnostics.length || sf.statements.length !== 1) {
    throw new Unsupported(`This is not a valid ${what}.`);
  }
  return { sf, statement: sf.statements[0] };
}

function parseSignature(signature, isConstructor) {
  const text = signature.trim().startsWith("(") ? signature.trim() : `(${signature})`;
  const { sf, statement } = parseSingle(
    isConstructor ? `class _ { constructor${text} {} }` : `function _${text} {}`, "signature",
  );
  const fn = isConstructor ? statement.members?.[0] : statement;
  if (!fn?.parameters || (isConstructor && statement.members.length !== 1)) {
    throw new Unsupported("This is not a valid signature.");
  }
  return {
    parameters: fn.parameters.map((p) => p.getText(sf)).join(", "),
    returnType: fn.type ? fn.type.getText(sf) : null,
  };
}

function parseType(text) {
  const { sf, statement } = parseSingle(`type _ = ${text}`, "type");
  if (!ts.isTypeAliasDeclaration(statement)) throw new Unsupported("This is not a valid type.");
  return statement.type.getText(sf);
}

function checkName(name, isPrivate) {
  const bare = isPrivate ? name.replace(/^#/, "") : name;
  const { statement } = parseSingle(`let ${bare};`, "name");
  const declared = statement.declarationList?.declarations;
  if (declared?.length !== 1 || declared[0].name.text !== bare) {
    throw new Unsupported("This is not a valid name.");
  }
  return isPrivate ? `#${bare}` : bare;
}

/** The end of a list element, with the comma that follows it. */
function endWithComma(sf, node) {
  const comma = /^\s*,/.exec(sf.text.slice(node.getEnd()));
  return node.getEnd() + (comma ? comma[0].length : 0);
}

function declarationsOf(symbol, nodes) {
  return [...nodes].filter(([, s]) => s === symbol).map(([n]) => n);
}

function deletion(sf, symbol, symbols, declared) {
  if (symbols.some((s) => s !== symbol && s.node === symbol.node)) {
    throw new Unsupported("Variables destructured together cannot be deleted one by one.");
  }
  const overloads = declared.filter((n) => ts.isFunctionLike(n) && !n.body && n !== symbol.node);
  return [symbol.node, ...overloads].map((node) => {
    const start = node.getStart(sf);
    if (ts.isVariableDeclaration(node)) {
      const list = node.parent.declarations;
      const i = list.indexOf(node);
      return i > 0
        ? { start: list[i - 1].getEnd(), end: node.getEnd(), text: "" }
        : { start, end: list[1].getStart(sf), text: "" };
    }
    const inList = ts.isObjectLiteralExpression(node.parent);
    return { start, end: inList ? endWithComma(sf, node) : node.getEnd(), text: "" };
  });
}

function renaming(sf, checker, symbol, declared, newName) {
  const named = declared
    .map((n) => (ts.isBinaryExpression(n) ? n.left.name : n.name))
    .filter((n) => n && (ts.isIdentifier(n) || ts.isPrivateIdentifier(n)) && n.text === symbol.name);
  if (!named.length) throw new Unsupported("This symbol has no name that can be changed.");
  const name = checkName(newName, ts.isPrivateIdentifier(named[0]));
  if (name === symbol.name) throw new Unsupported("The new name is the current one.");
  const places = new Map();
  for (const n of named) {
    const shorthand = ts.isBindingElement(n.parent) && !n.parent.propertyName &&
      ts.isObjectBindingPattern(n.parent.parent);
    places.set(n.getStart(sf), [n, shorthand ? `${n.text}: ${name}` : name]);
  }
  // Uses inside the symbol, such as recursion, follow: they are part of the same edit.
  const target = checker.getSymbolAtLocation(named[0]);
  (function visit(node) {
    if (ts.isIdentifier(node) && node.text === symbol.name && !places.has(node.getStart(sf)) &&
        checker.getSymbolAtLocation(node) === target) {
      places.set(node.getStart(sf), [node, name]);
    }
    ts.forEachChild(node, visit);
  })(symbol.node);
  return [...places.values()].map(([n, text]) => ({ start: n.getStart(sf), end: n.getEnd(), text }));
}

function functionOf(symbol, declared) {
  if (symbol.overloads) {
    throw new Unsupported("Overloaded functions are not supported: which signature would change?");
  }
  const fn = declared.find((n) => ts.isFunctionLike(n)) ??
    declared.map((n) => n.type).find((t) => t && ts.isFunctionTypeNode(t));
  if (!fn) throw new Unsupported("This symbol has no signature.");
  return fn;
}

function signatureChange(sf, fn, { parameters, returnType }) {
  const open = fn.getChildren(sf).find((c) => c.kind === K.OpenParenToken);
  const close = fn.getChildren(sf).find((c) => c.kind === K.CloseParenToken);
  const edits = [];
  const suffix = returnType === null ? "" : `: ${returnType}`;
  if (!open) {
    // `x => ...`
    const p = fn.parameters[0];
    const inner = parameters ?? p.getText(sf);
    return [{ start: p.getStart(sf), end: p.getEnd(), text: `(${inner})${suffix}` }];
  }
  if (parameters !== null) {
    edits.push({ start: open.getEnd(), end: close.getStart(sf), text: parameters });
  }
  if (returnType !== null) {
    if (ts.isConstructorDeclaration(fn) || ts.isSetAccessorDeclaration(fn)) {
      throw new Unsupported("Constructors and setters have no return type.");
    }
    edits.push(
      fn.type
        ? { start: fn.type.getStart(sf), end: fn.type.getEnd(), text: returnType }
        : { start: close.getEnd(), end: close.getEnd(), text: suffix },
    );
  }
  return edits;
}

function importRemoval(sf, specifier) {
  const isRequire = (d) =>
    d.initializer && ts.isCallExpression(d.initializer) &&
    d.initializer.expression.getText(sf) === "require" &&
    d.initializer.arguments[0]?.text === specifier;
  const found = sf.statements.filter(
    (n) =>
      ((ts.isImportDeclaration(n) || ts.isExportDeclaration(n)) &&
        n.moduleSpecifier?.text === specifier) ||
      (ts.isVariableStatement(n) && n.declarationList.declarations.every(isRequire)),
  );
  if (!found.length) throw new Unsupported(`This file does not import ${JSON.stringify(specifier)}.`);
  return found.map((n) => ({ start: n.getStart(sf), end: n.getEnd(), text: "" }));
}

/** Returns non-overlapping edits, in order. */
function planEdits(sf, checker, { symbols, nodes }, change) {
  if (change.kind === "remove_import") return importRemoval(sf, change.specifier);
  const symbol = symbols.find((s) => s.id === change.symbol);
  if (!symbol) throw new Unsupported("The symbol was not found in its file.");
  if (symbol.kind === "test") throw new Unsupported("Test cases cannot be simulated.");
  const declared = declarationsOf(symbol, nodes);
  let edits;
  if (change.kind === "delete") edits = deletion(sf, symbol, symbols, declared);
  else if (change.kind === "rename") {
    edits = renaming(sf, checker, symbol, declared, change.new_name);
  } else {
    const fn = functionOf(symbol, declared);
    edits = signatureChange(
      sf, fn,
      change.kind === "signature"
        ? parseSignature(change.signature, ts.isConstructorDeclaration(fn))
        : { parameters: null, returnType: parseType(change.return_type) },
    );
  }
  return edits.sort((a, b) => a.start - b.start);
}

module.exports = { planEdits, Unsupported };
