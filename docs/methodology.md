# Methodology

## What is extracted

Functions, classes, methods, constructors, accessors, interfaces, type aliases, enums, namespaces
and top-level variables, with parameters, return type, export names and location. Functions are
recognised whatever their form: declarations, arrow functions, object members, class properties,
CommonJS exports and `owner.name = function`.

A return type is marked `declared` when it is written in the source or in JSDoc, and `inferred` when
TypeScript computed it. If TypeScript can only say `any`, no type is reported.

## Relations

| Relation | Example |
|---|---|
| `calls` | `f()`, `a.f()`, `super()`, `new A()` for its constructor |
| `instantiates` | `new A()` |
| `renders` | `<A/>` |
| `references` | `f` passed as a callback, a constant, a field of a type |
| `uses_type` | `(a: A)`, `typeof f` |
| `extends`, `implements` | Class and interface headers |
| `overrides` | A member that redefines or implements one of a base type |
| `imports`, `reexports` | From a file to a symbol or a file |
| `contains` | From a file or symbol to its members |

A use belongs to the innermost symbol around it, or to the file when there is none. Uses of a class
member that is not a symbol, such as a field, count as uses of the class.

## Confirmed, potential, unresolved

- **Confirmed**: the compiler resolved the name to that declaration.
- **Potential**: the call goes to an interface or base member, and may run any member that overrides
  it. A chain is potential as soon as one of its steps is.
- **Unresolved**: the compiler does not know the target. The call is listed with a reason
  (`untyped_receiver`, `unknown_name`, `unresolved_import`, `computed_member`) and creates no edge.
  `deps` shows unresolved calls that have the same name as the symbol, as a hint.

Calls to external packages are neither edges nor unresolved. Calls to a callback received as a
parameter are not listed: the dependency is recorded where the function is passed.

## Import status

| Status | Meaning |
|---|---|
| `internal` | Resolved to a scanned file |
| `excluded` | Resolved to a repository file that was not scanned |
| `asset` | Resolved to a file that is not code |
| `external` | Installed, declared in a `package.json`, or provided by the runtime |
| `unresolved` | None of the above; the reason is given |

Reasons are `file_not_found`, `module_not_found` and `computed_specifier`.

## How results are verified

1. The symbols and imports of `sample-shop` are compared with lists written by hand. Its 96
   dependencies were generated, then reviewed line by line against the sources.
2. Two scans of the same content give the same fingerprint, wherever the repository is.
3. On real code, every named declaration found by Tree-sitter must be found by the engine too.

| Repository | Commit | Files | Symbols | Checked declarations | Missed |
|---|---|---|---|---|---|
| expressjs/express | `43fca52` | 142 | 344 | 125 | 0 |
| pmndrs/zustand | `e76346b` | 50 | 435 | 233 | 0 |
| honojs/hono | `d21b2d8` | 428 | 3660 | 1463 | 0 |

Measured on 2026-12-20, without installing the packages of these repositories. The check covers
named functions, classes, class members, interfaces, type aliases and enums. It does not cover
arrow functions, object members, return types or import resolution, which rely on the tests.
The first run missed 2 declarations in Hono, both in class expressions. They are now extracted.
Symbol counts date from milestone 1, before test cases became symbols.

4. On the same commits, references to top-level functions, classes and types are compared with "find
   all references", which TypeScript computes in the opposite direction.

| Repository | Symbols checked | Reference lines | Missed |
|---|---|---|---|
| express | 82 | 361 | 6 |
| zustand | 167 | 1050 | 8 |
| hono | 410 (sample) | 4628 | 2 |

This check found a real defect: calls to functions whose type is declared apart were lost in other
files. It is fixed. The 16 lines left have three causes. Six in zustand are module augmentations, a
limitation. Two in hono come from a package whose tsconfig cannot resolve an import, also a limitation.
The other eight are not errors of the engine: the script uses a single tsconfig, or follows
`module.exports = express()` to a function that the line does not use.

Both tools rely on the TypeScript type checker, so this is not a fully independent proof. Members of
classes are covered by the tests only.
