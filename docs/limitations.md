# Limitations

## Not implemented yet

Git, impact, simulation, risk, AI, MCP and
the dashboard. See the status table in the README.

## Static analysis

- JavaScript can choose modules, methods and properties at run time. Computed imports are reported
  as unresolved. Functions attached dynamically (`obj[name] = ...`, mixins) are not seen.
- Only `owner.name = function` at the top level of a file, with an owner declared before it in that
  file, becomes a member.
- Methods of object literals are extracted for top-level variables, not for objects passed as
  arguments.
- Anonymous callbacks are not symbols. Named functions inside them are, as local symbols.
- Without `node_modules`, types that come from packages are unknown and some return types are missing.

- Objects that receive their methods at run time are opaque. In Express, whose application is built by
  a mixin, most `app.use()` calls are unresolved.
- A class that matches an interface without `implements` is not linked to it.
- Module augmentations (`declare module "./a" { ... }`) are not linked to the module they extend.
- When a package imports files governed by another tsconfig, they are read with its own options. If
  those cannot resolve an import, the calls that depend on it are unresolved.
- Dependencies through strings, events, HTTP, databases or dependency injection are invisible.

## Files

- Vue, Svelte and Astro files are not read.
- `.d.ts` files are skipped by default, but still inform the compiler.
- A directory named `dist`, `generated` or `coverage` is skipped even if it holds source code. `build`
  and `out` are scanned when a `.gitignore` exists and does not list them.
- A source file named `secrets.ts` or `credentials.ts` is skipped on purpose.
- Every skipped path is listed in the result with its reason.

## Speed

Type checking dominates. Hono (428 files, 27 tsconfigs) takes tens of seconds, and every command scans
again: there is no cache yet.

## Platform

- Tested on Windows 11 with Python 3.14 and Node.js 24 only.
- Windows Smart App Control can block unsigned launchers such as `pytest.exe`. The documented
  commands use `python -m`, which does not need them.
- The package must be used from a copy of the repository: a built wheel does not include the
  TypeScript compiler.
