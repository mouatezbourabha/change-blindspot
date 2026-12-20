"use strict";
// Fingerprints of code that ignore comments, layout, semicolons and quote style, so that two
// versions of a symbol can be compared without keeping their source.
const { createHash } = require("node:crypto");
const ts = require("typescript");

const K = ts.SyntaxKind;

/** An import or a re-export, compared on its own. */
function isModuleLink(node) {
  if (ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) return true;
  return ts.isVariableStatement(node) && node.declarationList.declarations.every(
    ({ initializer: i }) =>
      i && ts.isCallExpression(i) && ts.isIdentifier(i.expression) && i.expression.text === "require",
  );
}

/**
 * Sets `hash` and `tokens` on every symbol, and returns the hash of the code outside symbols.
 * Nested symbols are left out of their parents: changing a method does not change its class.
 * A symbol's own name is masked, so that a renamed symbol keeps its hash.
 */
function hashSymbols(sf, symbols, nodes) {
  function digest(roots, owner) {
    const hash = createHash("sha256");
    let tokens = 0;
    const visit = (node) => {
      const symbol = nodes.get(node);
      // Variables destructured together share one statement.
      if (symbol && symbol.node !== owner?.node) return;
      if (!owner && isModuleLink(node)) return;
      if (node.kind === K.SemicolonToken || node.kind === K.EndOfFileToken) return;
      if (node.kind >= K.FirstJSDocNode && node.kind <= K.LastJSDocNode) return;
      const children = node.getChildren(sf);
      if (children.length) return children.forEach(visit);
      const text =
        ts.isStringLiteral(node) ? JSON.stringify(node.text)
        : owner && ts.isIdentifier(node) && node.text === owner.name ? "\u0001"
        : node.getText(sf);
      if (!text) return;
      tokens++;
      hash.update(`${text}\u0000`);
    };
    roots.forEach(visit);
    return { hash: hash.digest("hex").slice(0, 16), tokens };
  }

  // Overload signatures precede the implementation, and belong to it.
  const signatures = new Map();
  for (const [node, symbol] of nodes) {
    if (ts.isFunctionLike(node) && !node.body && node !== symbol.node) {
      signatures.set(symbol, [...(signatures.get(symbol) ?? []), node]);
    }
  }
  for (const s of symbols) Object.assign(s, digest([...(signatures.get(s) ?? []), s.node], s));
  return digest([sf], null).hash;
}

module.exports = { hashSymbols };
