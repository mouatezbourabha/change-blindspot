"use strict";
// File access for the TypeScript compiler, restricted to the repository.
// The compiler may ask whether any repository path exists, but may only read scanned
// files, configuration and type declarations. Nothing is written or executed.
const fs = require("node:fs");
const path = require("node:path");
const ts = require("typescript");

const slash = (p) => p.replace(/\\/g, "/");
const SECRET = /^\.env($|[._-])|^(secrets?|credentials?)\.|\.secrets?\./i;

function createRepository(rootPath, files) {
  const root = slash(path.resolve(rootPath));
  const libDir = slash(path.dirname(require.resolve("typescript")));
  const fold = (p) => (ts.sys.useCaseSensitiveFileNames ? p : p.toLowerCase());
  const scanned = new Map(files.map((f) => [fold(`${root}/${f}`), f]));
  const realpaths = new Map();
  const sourceFiles = new Map();

  const absolute = (p) => slash(path.resolve(root, p));
  const within = (p, dir) => fold(p) === fold(dir) || fold(p).startsWith(`${fold(dir)}/`);

  function realpath(p) {
    const abs = absolute(p);
    if (!realpaths.has(abs)) {
      let real = abs;
      // Never touch the disk for a path that is outside to begin with.
      if (within(abs, root) || within(abs, libDir)) {
        try {
          real = slash(fs.realpathSync.native(abs));
        } catch (error) {
          // A missing file keeps its path. Anything else fails closed, as outside the root.
          real = error.code === "ENOENT" || error.code === "ENOTDIR" ? abs : "";
        }
      }
      realpaths.set(abs, real);
    }
    return realpaths.get(abs);
  }
  const allowed = (p) => {
    const abs = absolute(p);
    if (!within(abs, root) && !within(abs, libDir)) return false;
    const real = realpath(abs);
    return within(real, root) || within(real, libDir);
  };
  /** Repository-relative path, or null when outside. */
  const relative = (p) => {
    const real = realpath(p);
    return within(real, root) ? real.slice(root.length + 1) : null;
  };
  /** Path as listed by the scanner, or null when the file was not scanned. */
  const scannedPath = (p) => scanned.get(fold(realpath(p))) ?? null;

  function readable(p, anyJson) {
    if (!allowed(p)) return false;
    const real = realpath(p);
    if (within(real, libDir) || scannedPath(real)) return true;
    const name = path.posix.basename(real);
    if (SECRET.test(name)) return false;
    if (/\.d\.([^.]+\.)?[cm]?ts$/.test(name) || name === "package.json") return true;
    return anyJson && name.endsWith(".json");
  }
  const reader = (anyJson) => (p, encoding) =>
    readable(p, anyJson) ? ts.sys.readFile(p, encoding) : undefined;

  const shared = {
    fileExists: (p) => allowed(p) && ts.sys.fileExists(p),
    directoryExists: (p) => allowed(p) && ts.sys.directoryExists(p),
    getDirectories: (p) => (allowed(p) ? ts.sys.getDirectories(p) : []),
    realpath,
    getCurrentDirectory: () => root,
  };

  return {
    root,
    absolute,
    relative,
    scannedPath,
    exists: shared.fileExists,
    /** Removes absolute paths from text that leaves this process. */
    scrub: (text) => text.split(`${root}/`).join("").split(root).join("."),
    configHost: {
      ...shared,
      useCaseSensitiveFileNames: ts.sys.useCaseSensitiveFileNames,
      readFile: reader(true),
      readDirectory: (dir, ...rest) =>
        allowed(dir) ? ts.sys.readDirectory(dir, ...rest).filter(allowed) : [],
      onUnRecoverableConfigFileDiagnostic: () => {},
    },
    compilerHost(options) {
      const host = ts.createCompilerHost(options, true);
      const readFile = reader(false);
      // Programs may share parsed files only when every option that affects them is equal.
      const { paths, baseUrl, pathsBasePath, configFilePath, types, typeRoots, ...rest } = options;
      const group = JSON.stringify(rest);
      return Object.assign(host, shared, {
        readFile,
        writeFile: () => {},
        getSourceFile(name, languageVersion) {
          const key = `${fold(name)}\n${JSON.stringify(languageVersion)}\n${group}`;
          if (!sourceFiles.has(key)) {
            const text = readFile(name);
            sourceFiles.set(
              key,
              text === undefined ? undefined : ts.createSourceFile(name, text, languageVersion, true),
            );
          }
          return sourceFiles.get(key);
        },
      });
    },
  };
}

module.exports = { createRepository };
