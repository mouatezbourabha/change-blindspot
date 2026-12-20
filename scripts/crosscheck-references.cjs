"use strict";
// Compares the references found by the engine with "find all references", the editor feature
// of the TypeScript language service, which searches in the opposite direction.
//
//   uv run python -m change_blindspot scan PATH --json scan.json
//   node scripts/crosscheck-references.cjs scan.json [SAMPLE_SIZE]
//
// Only the main tsconfig options are used: repositories with several of them need care.
const fs = require("node:fs");
const path = require("node:path");
const ts = require("../src/change_blindspot/parser/extractor/node_modules/typescript");

const scan = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const size = Number(process.argv[3] ?? 300);
const root = scan.root.replace(/\\/g, "/");
const absolute = (p) => `${root}/${p}`;
const configPath = absolute("tsconfig.json");
const config = fs.existsSync(configPath)
  ? ts.parseJsonConfigFileContent(ts.readConfigFile(configPath, ts.sys.readFile).config, ts.sys, root)
      .options
  : { module: ts.ModuleKind.ESNext, moduleResolution: ts.ModuleResolutionKind.Bundler };
const options = { ...config, allowJs: true, noEmit: true, resolveJsonModule: false };
const names = scan.files.map((f) => absolute(f.path));
const service = ts.createLanguageService({
  getScriptFileNames: () => names,
  getScriptVersion: () => "1",
  getScriptSnapshot: (f) => {
    const text = ts.sys.readFile(f);
    return text === undefined ? undefined : ts.ScriptSnapshot.fromString(text);
  },
  getCurrentDirectory: () => root,
  getCompilationSettings: () => options,
  getDefaultLibFileName: ts.getDefaultLibFilePath,
  fileExists: ts.sys.fileExists,
  readFile: ts.sys.readFile,
  readDirectory: ts.sys.readDirectory,
  directoryExists: ts.sys.directoryExists,
  getDirectories: ts.sys.getDirectories,
});
const program = service.getProgram();

const ours = new Map();
for (const d of scan.dependencies) {
  if (!ours.has(d.target)) ours.set(d.target, new Set());
  for (const line of d.lines) ours.get(d.target).add(`${d.file}:${line}`);
}

const named = scan.symbols.filter(
  (s) => ["function", "class", "interface", "enum", "type_alias"].includes(s.kind) &&
    !s.parent_id && !s.is_local && s.name !== "default",
);
function isOwnDeclaration(token) {
  const p = token.parent;
  if (ts.isExportSpecifier(p) || ts.isExportAssignment(p) || p.name === token) return true;
  for (let n = p; ts.isPropertyAccessExpression(n) || ts.isBinaryExpression(n); n = n.parent) {
    if (ts.isBinaryExpression(n) && /exports|prototype/.test(n.left.getText())) return true;
    if (ts.isBinaryExpression(n) && ts.isFunctionExpression(n.right)) return true;
  }
  return false;
}

const step = Math.max(1, Math.floor(named.length / size));
let total = 0;
let checked = 0;
const missed = [];
const extra = [];
for (let i = 0; i < named.length; i += step) {
  const s = named[i];
  const sf = program.getSourceFile(absolute(s.file));
  const start = sf.getPositionOfLineAndCharacter(s.start_line - 1, 0);
  const offset = sf.text.slice(start).search(new RegExp(`(?<![\\w$])${s.name.replace(/\$/g, "\\$&")}(?![\\w$])`));
  const groups = service.findReferences(sf.fileName, start + offset);
  if (!groups) continue;
  checked++;
  const theirs = new Set();
  for (const group of groups) {
    for (const r of group.references) {
      const file = path.posix.relative(root, r.fileName.replace(/\\/g, "/"));
      const line = program.getSourceFile(r.fileName).getLineAndCharacterOfPosition(r.textSpan.start).line + 1;
      // Not dependencies: uses inside the symbol, comments, closing tags, and exports,
      // overloads or `Owner.member = ...` in its own file.
      const inside = file === s.file && line >= s.start_line && line <= s.end_line;
      const token = ts.getTokenAtPosition(program.getSourceFile(r.fileName), r.textSpan.start);
      if (inside || token.flags & ts.NodeFlags.JSDoc) continue;
      if (file === s.file && isOwnDeclaration(token)) continue;
      if (ts.isJsxClosingElement(token.parent)) continue;
      theirs.add(`${file}:${line}`);
    }
  }
  const mine = ours.get(s.id) ?? new Set();
  for (const at of theirs) {
    total++;
    if (!mine.has(at)) missed.push(`${s.id}  <-  ${at}`);
  }
  // Reading a field counts as using its type, which an editor does not show.
  const hasFields = s.kind !== "function";
  for (const at of mine) if (!theirs.has(at) && !hasFields) extra.push(`${s.id}  <-  ${at}`);
}
console.log(`${checked} symbols, ${total} reference lines, ${missed.length} missed, ${extra.length} extra on functions`);
const source = (at) => {
  const [, file, line] = at.match(/<-  (.*):(\d+)$/);
  return `${at}   ${fs.readFileSync(absolute(file), "utf8").split("\n")[line - 1].trim().slice(0, 90)}`;
};
if (missed.length) console.log(`Missed:\n  ${missed.slice(0, 25).map(source).join("\n  ")}`);
if (extra.length) console.log(`Extra:\n  ${extra.slice(0, 15).map(source).join("\n  ")}`);
