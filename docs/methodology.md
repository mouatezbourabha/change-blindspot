# Methodology

## What is extracted

Functions, classes, methods, constructors, accessors, interfaces, type aliases, enums, namespaces
and top-level variables, with parameters, return type, export names and location. Functions are
recognised whatever their form: declarations, arrow functions, object members, class properties,
CommonJS exports and `owner.name = function`.

A return type is marked `declared` when it is written in the source or in JSDoc, and `inferred` when
TypeScript computed it. If TypeScript can only say `any`, no type is reported.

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

1. The symbols and imports of `sample-shop` are compared with lists written by hand.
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
