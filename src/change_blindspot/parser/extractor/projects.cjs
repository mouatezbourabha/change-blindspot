"use strict";
// Groups files by the tsconfig that governs them, so that each group is compiled with
// the options its authors chose.
const path = require("node:path");
const ts = require("typescript");

const FALLBACK = {
  target: ts.ScriptTarget.ESNext,
  module: ts.ModuleKind.ESNext,
  moduleResolution: ts.ModuleResolutionKind.Bundler,
  jsx: ts.JsxEmit.Preserve,
};
const DROPPED = [
  "plugins", "incremental", "composite", "tsBuildInfoFile", "declaration", "declarationMap",
  "emitDeclarationOnly", "outFile", "maxNodeModuleJsDepth",
];
// "No inputs were found" is harmless here: the scanner chooses the files.
const IGNORED_ERRORS = new Set([18002, 18003]);

function safeOptions(options) {
  const result = { ...options };
  for (const key of DROPPED) delete result[key];
  return Object.assign(result, {
    allowJs: true,
    checkJs: false,
    noEmit: true,
    skipLibCheck: true,
    resolveJsonModule: false, // Data files are never read.
  });
}

function groupByProject(repo, files, warn) {
  const parsed = new Map();

  function load(configPath) {
    if (parsed.has(configPath)) return parsed.get(configPath);
    const config =
      ts.getParsedCommandLineOfConfigFile(configPath, { allowJs: true }, repo.configHost) ?? null;
    parsed.set(configPath, config);
    if (!config) return null;
    for (const error of config.errors) {
      if (IGNORED_ERRORS.has(error.code)) continue;
      const text = ts.flattenDiagnosticMessageText(error.messageText, " ");
      warn("tsconfig", `${repo.relative(configPath)}: ${repo.scrub(text)}`);
    }
    config.covered = new Set(config.fileNames.map(repo.scannedPath));
    return config;
  }

  function nearest(file) {
    for (let dir = path.posix.dirname(file); ; dir = path.posix.dirname(dir)) {
      for (const name of ["tsconfig.json", "jsconfig.json"]) {
        const candidate = repo.absolute(path.posix.join(dir, name));
        if (repo.exists(candidate)) return candidate;
      }
      if (dir === ".") return null;
    }
  }

  /** A "solution" tsconfig delegates to its references; pick the one that covers the file. */
  function covering(configPath, file, seen = new Set()) {
    if (seen.has(configPath)) return null;
    seen.add(configPath);
    const config = load(configPath);
    if (!config) return null;
    if (config.covered.has(file)) return configPath;
    for (const reference of config.projectReferences ?? []) {
      const target = ts.resolveProjectReferencePath(reference);
      const found = repo.exists(target) ? covering(target, file, seen) : null;
      if (found) return found;
    }
    return null;
  }

  const groups = new Map();
  for (const file of files) {
    const closest = nearest(file);
    const chosen = closest && (covering(closest, file) ?? closest);
    const key = chosen ?? "";
    if (!groups.has(key)) {
      const config = chosen ? load(chosen) : null;
      groups.set(key, {
        tsconfig: chosen ? repo.relative(chosen) : null,
        options: safeOptions(config?.options ?? FALLBACK),
        ambient: (config?.fileNames ?? []).filter((f) => /\.d\.[cm]?ts$/.test(f)),
        files: [],
      });
    }
    groups.get(key).files.push(file);
  }
  return [...groups.values()];
}

module.exports = { groupByProject };
