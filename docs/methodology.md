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

## Changes

| Kind | Meaning |
|---|---|
| `added`, `removed` | The identifier exists in one version only |
| `modified` | The signature, return type, exports, base types or code differ |
| `renamed` | One removed and one added symbol hold the same code |

Renames are matched only when there is a single candidate on each side and at least 12 tokens of code.
Otherwise the result is an addition and a removal. Files are matched when half of their code is shared.

A change is `incompatible` when existing uses may stop compiling, judging from the signature, the return
type and the exports alone: a removed or required parameter, another type, a lost export. This is a
reading of declarations, not a compilation.

When only an inferred return type differs and the code of the symbol does not, the symbol is not
reported: the cause is elsewhere.

## Impact

Each changed symbol is followed to everything that depends on it. A removed symbol is followed in the
old version, the only one where it has uses; these entries are marked `from_base`. New symbols are not
followed, since whatever uses them changed too, unless they override a member of a base type. Code
outside symbols is followed to the files that import it.

`broken_uses` lists unchanged code that used a symbol which no longer exists and found no replacement.

*Affected* means that a chain of dependencies exists. It does not mean that something will break.

## Simulation

| Result | Meaning |
|---|---|
| `errors` | TypeScript errors that exist only with the change, at their line in the current file |
| `in_target` | The error is inside the changed symbol, whose body you would adapt anyway |
| `unflagged_uses` | Direct uses where the compiler finds no error: compatible, or beyond its reach |
| `orphaned` | After a deletion, symbols that nothing else in the repository uses |

Only the declaration changes, not its uses: a rename shows what would have to follow. Uses inside the
symbol itself, such as recursion, are renamed with it. JavaScript files are checked too. Files that import
the target, directly or not, are checked, up to 500. Errors about unused code are ignored.

One error can cause others. Removing a type that many others build on can produce hundreds of errors, most
of which disappear when the first ones are fixed.

## Risk score

The score is the sum of the points below, scaled to 100 over the factors that could be evaluated. It is
a **heuristic to prioritise attention**. The weights come from judgement, not from data about defects, and
have not been calibrated.

| Factor | Maximum | Share of the maximum |
|---|---|---|
| `compatibility` | 25 | Simulation: 0, or 0.5 + 0.5 s(errors, 5). Git: the same with broken uses, or 0.4 + 0.2 s(incompatible declarations, 3) |
| `direct_consumers` | 15 | s(symbols outside tests that depend directly, 5) |
| `missing_tests` | 15 | Mean over targets: 0 if a test reaches it, 0.5 if only potentially, 1 if none does |
| `reach` | 10 | s(files affected outside tests, 10) |
| `public_api` | 10 | 1 if re-exported by another file, 0.4 if exported |
| `uncertainty` | 10 | s(direct potential uses + unresolved calls with the same name, 5) |
| `critical_modules` | 5 | 1 if changed, 0.6 if affected. Left out when none is configured |
| `modules` | 5 | s(directories affected - 1, 3) |
| `depth` | 5 | s(length of the longest chain, 5) |

`s(n, h) = n / (n + h)`: 0 for nothing, one half at `h`, never 1. `missing_tests` is left out for types,
which cannot be tested. Categories start at 25 (moderate), 50 (high) and 75 (critical). `RiskConfig` changes
every weight and threshold. Each factor comes with its evidence, and the report lists what it does not know.

## Recommended tests

These come from fixed rules, not from Claude.

- **To run**: tests that reach a target, confirmed ones first, then the nearest.
- **Not covered**: functions and classes that no test reaches, or only through a call decided at run time.
- **Cases worth testing**: optional, rest and array parameters; results that may be `undefined` or `null`;
  asynchronous functions that may reject; implementations of a changed member; code that changed behind the
  same signature; and, after a simulation, uses that the compiler accepts.

## Verification of explanations

| Check | Effect |
|---|---|
| The answer does not follow the schema, is cut short or is a refusal | No explanation, with the reason |
| A statement cites a fact that does not exist | Removed |
| It names a file or a line absent from the facts | Removed |
| It quotes a name absent from the facts, while claiming to be supported | Removed |
| It claims that something was run | Removed |
| It claims support without citing a fact | Relabelled as a hypothesis |

Removed statements are counted and explained in the output. These checks catch invented references. They
do not tell whether the reasoning is right.

## Python

- A test is a function or method that pytest collects: `test...` in a test file, in a `Test...` class or not.
  A test that takes a fixture depends on it.
- Names that start with an underscore are not exported, unless `__all__` says otherwise.
- The name of a parameter is part of the signature, since callers may use it: renaming one is incompatible.
- A module outside the repository is external, even when it is not installed.
- For another version, such as a commit, the Python files are written to a private temporary directory, because
  Pyright only reads directories. It is deleted afterwards.

Simulations are verified like those of TypeScript: symbols drawn at random are really deleted or renamed in a
copy, which the `pyright` command then checks.

| Repository | Deletions and renames | Real errors | Missed | Predicted in vain |
|---|---|---|---|---|
| pallets/click | 16 | 178 | 0 | 0 |
| pallets/flask | 12 | 50 | 0 | 0 |

Both sides use Pyright: this verifies the edits, the choice of files and the positions.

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

5. On real commits, every changed line reported by `git diff -w` must belong to something the engine
   reports as changed, and every modified symbol must contain a changed line.

| Repository | Commits | Changed lines | Symbol changes | Lines not covered | Groundless changes |
|---|---|---|---|---|---|
| express | 25 | 2035 | 51 | 0 | 0 |
| zustand | 25 | 38090 | 116 | 0 | 0 |
| hono | 6 | 232 | 45 | 0 | 0 |

Most lines in zustand are in files that are not source code, which the check ignores. It verifies what
changed, not the impact, which relies on the graph and on tests with known answers.

6. Simulations are compared with reality: a copy of the repository is edited with plain text operations,
   and compiled by `tsc`. The places and codes of the new errors must be the same.

| Repository | Deletions and renames | Real errors | Missed | Predicted in vain |
|---|---|---|---|---|
| zustand | 24 | 2228 | 0 | 0 |
| hono (`tsconfig.build.json`) | 12 | 24 | 0 | 0 |

Symbols were drawn at random among exported functions, classes and types. The other three changes are
covered by tests with known answers. Both sides use the same compiler, so this verifies the edits, the
choice of files and the positions, not TypeScript itself.

About check 4: both tools rely on the TypeScript type checker, so this is not a fully independent proof. Members of
classes are covered by the tests only.
