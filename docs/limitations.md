# Limitations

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

- A method reached through an object that is passed around (`register(api)`) is not linked to the code
  that receives the object.

## Changes

- Only source files are compared. Changed `package.json` and `tsconfig` files are listed, but their
  effects are not analysed. New ones are noticed between commits, not in the working tree.
- Both versions are read with the packages installed now.
- Reordering statements counts as a change of code, and so does a trailing comma.

## Python

- Without annotations, the type of a parameter is unknown, and so are the methods called on it. In Flask, 1016
  calls are unresolved, many of them on a test client received as an untyped fixture.
- Inferred return types are not shown.
- Code loaded or patched at run time (`importlib`, `getattr`, `setattr`, `monkeypatch`) is invisible.
- The types of installed packages are used only when the repository has a `.venv` or `venv` directory.
- Notebooks and `.pyi` files are not analysed.
- Renaming a property does not rename its setter.

## Simulation and risk

- A type check says nothing about behaviour: a change that compiles can still break a program.
- JavaScript without annotations accepts most calls. Errors there are few, and their absence means little.
- Overloaded functions cannot change signature, and variables destructured together cannot be deleted.
- One change at a time, in the working tree only.
- The risk score is not calibrated on real defects. Compare scores within a repository, not across them.
- Test coverage is static: it tells whether a test can reach a symbol, not whether it checks it.

## Explanations and tests

- Explanations have been tested with the real SDK against a local server that imitates the Claude API. They
  have **not** been tried with the real API: the quality of the answers is unknown.
- Verification covers references, not reasoning. Invented names written without quotation marks can pass.
- Suggested cases are ideas derived from declarations. They do not know what the code is meant to do.

## MCP

- The protocol is tested with a real client and a real process. Claude Code 2.1.353 connects and lists the six
  tools. A call decided by Claude itself has not been observed yet.
- The first question about a large repository can take a minute, which may exceed the time limit of a client.

## Dashboard

- It analyses one repository at a time, for one person.
- The interface is in English or French. Names of symbols, options and files are not translated.
- A long analysis cannot be cancelled, and shows elapsed time rather than progress.
- Reading and writing a property with both a getter and a setter count as uses of both.
- Tested in Edge, on Windows, at desktop and phone widths.

## Files

- Vue, Svelte and Astro files are not read.
- `.d.ts` files are skipped by default, but still inform the compiler.
- A directory named `dist`, `generated` or `coverage` is skipped even if it holds source code. `build`
  and `out` are scanned when a `.gitignore` exists and does not list them.
- A source file named `secrets.ts` or `credentials.ts` is skipped on purpose.
- Every skipped path is listed in the result with its reason.

## Speed

Type checking dominates. Hono (428 files, 27 tsconfigs) takes tens of seconds, the first time. Later
questions reuse the scan until a file changes; any change means a complete new scan. Simulations are never
reused. A change inside an excluded directory, such as `dist`, is not noticed.

## Platform

- Tested on Windows 11 with Python 3.14 and Node.js 24 only.
- Windows Smart App Control can block unsigned launchers such as `pytest.exe`. The documented
  commands use `python -m`, which does not need them.
- The package must be used from a copy of the repository: a built wheel does not include the
  TypeScript compiler.
