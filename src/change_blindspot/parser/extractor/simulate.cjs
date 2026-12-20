"use strict";
// Type-checks the repository with and without a hypothetical change, and returns the errors
// that only exist with it. Existing errors, and those due to missing packages, cancel out.
const ts = require("typescript");
const { planEdits, Unsupported } = require("./edits.cjs");
const { extractSymbols } = require("./symbols.cjs");

// "Declared but never used" and the like: true, but a change does not break anything by it.
const IGNORED = new Set([6133, 6138, 6192, 6196, 6198, 6199, 6205]);

function applyEdits(text, edits) {
  let result = "";
  let last = 0;
  for (const e of edits) {
    result += text.slice(last, e.start) + e.text;
    last = e.end;
  }
  return result + text.slice(last);
}

/** Maps a position in the changed text to the original one. */
function originalPosition(position, edits) {
  let shift = 0;
  for (const e of edits) {
    const start = e.start + shift;
    if (position < start) break;
    if (position < start + e.text.length) return e.start;
    shift += e.text.length - (e.end - e.start);
  }
  return position - shift;
}

function simulate(repo, groups, { file, check, change }) {
  const target = repo.absolute(file);
  const isTarget = (name) => repo.scannedPath(name) === file;
  const checked = new Set([...check, file]);
  const optionsOf = (group) => ({ ...group.options, checkJs: true });
  const rootNames = (group) => [...group.files.map(repo.absolute), ...group.ambient];

  const own = groups.find((g) => g.files.includes(file));
  const program = ts.createProgram(rootNames(own), optionsOf(own), repo.compilerHost(optionsOf(own)));
  const sf = program.getSourceFile(target);
  const checker = program.getTypeChecker();
  let edits;
  try {
    edits = planEdits(sf, checker, extractSymbols(sf, checker), change);
  } catch (error) {
    if (error instanceof Unsupported) return { unsupported: error.message };
    throw error;
  }
  const text = applyEdits(sf.text, edits);

  function diagnose(program, group, changed) {
    const found = new Map();
    for (const path of group.files) {
      const source = checked.has(path) && program.getSourceFile(repo.absolute(path));
      if (!source) continue;
      for (const d of program.getSemanticDiagnostics(source)) {
        if (d.category !== ts.DiagnosticCategory.Error || IGNORED.has(d.code)) continue;
        const moved = changed && path === file;
        const start = moved ? originalPosition(d.start ?? 0, edits) : (d.start ?? 0);
        const message = repo.scrub(ts.flattenDiagnosticMessageText(d.messageText, " "));
        const original = path === file ? sf : source;
        const line = original.getLineAndCharacterOfPosition(Math.min(start, original.end)).line + 1;
        found.set(`${path}\n${d.code}\n${start}\n${message}`, { file: path, line, code: `TS${d.code}`, message });
      }
    }
    return found;
  }

  const errors = [];
  let baseline = 0;
  let filesChecked = 0;
  for (const group of groups) {
    if (!group.files.some((f) => checked.has(f))) continue;
    filesChecked += group.files.filter((f) => checked.has(f)).length;
    const options = optionsOf(group);
    const before =
      group === own ? program : ts.createProgram(rootNames(group), options, repo.compilerHost(options));
    const host = repo.compilerHost(options);
    const read = host.getSourceFile;
    host.getSourceFile = (name, languageVersion) =>
      isTarget(name)
        ? ts.createSourceFile(name, text, languageVersion, true)
        : read(name, languageVersion);
    const after = ts.createProgram(rootNames(group), options, host);
    const known = diagnose(before, group, false);
    baseline += known.size;
    for (const [key, error] of diagnose(after, group, true)) if (!known.has(key)) errors.push(error);
  }
  const syntax = ts.createSourceFile(target, text, ts.ScriptTarget.ESNext, true);
  return {
    errors,
    baseline_errors: baseline,
    files_checked: filesChecked,
    valid_syntax: syntax.parseDiagnostics.length <= sf.parseDiagnostics.length,
  };
}

module.exports = { simulate };
