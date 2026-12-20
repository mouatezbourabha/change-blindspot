# Limitations

## Not implemented yet

Function calls, inheritance links, the dependency graph, Git, impact, simulation, risk, AI, MCP and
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

## Files

- Vue, Svelte and Astro files are not read.
- `.d.ts` files are skipped by default, but still inform the compiler.
- A directory named `dist`, `generated` or `coverage` is skipped even if it holds source code. `build`
  and `out` are scanned when a `.gitignore` exists and does not list them.
- A source file named `secrets.ts` or `credentials.ts` is skipped on purpose.
- Every skipped path is listed in the result with its reason.

## Platform

- Tested on Windows 11 with Python 3.14 and Node.js 24 only.
- Windows Smart App Control can block unsigned launchers such as `pytest.exe`. The documented
  commands use `python -m`, which does not need them.
- The package must be used from a copy of the repository: a built wheel does not include the
  TypeScript compiler.
