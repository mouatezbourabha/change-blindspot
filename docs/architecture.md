# Architecture

```
working tree        commit, read by vcs/ from the Git object database
   |                   |
   v                   v
scanner/     Python    selects files, hashes them, reports what it leaves out
   |
   v
parser/      Python    starts the extractor and validates its output
  extractor/ Node.js   TypeScript compiler: symbols, imports, references
  python/    Python    `ast` for structure and names, Pyright for types
   |
   v
engine.py    scan_repository() -> ScanResult
   |
   v
graph/       DependencyGraph(scan): lookup, traversal, paths, cycles
   |
   v
analyzer/    compare(before, after) -> ChangeSet, analyze(...) -> ImpactReport
simulator/   simulate(scan, graph, scenario) -> SimulationReport
risk/        assess(impact, graphs, config) -> RiskReport
recommender/ recommend_tests(impact, graphs, simulation) -> Recommendations
   |
   v
ai/          explain(report) -> ExplanationResult, optional
  client/    Node.js   official Anthropic SDK
   |
   v
cli.py, mcp_server/, api/   three ways in, on the same functions
                     |
                     v
dashboard/           Next.js, exported as static files and served by api/

cache.py, storage/   reused scans and past analyses, in ~/.change-blindspot
```

`models.py` holds every data contract as an immutable Pydantic model that rejects unknown fields.

## The graph

Nodes are files and symbols, tests included. In JavaScript a module is a file, so there is no separate
module node. An edge goes from the dependent to what it depends on, and carries its relation, lines,
detection method and status. NetworkX stores it; `DependencyGraph` is the only code that knows.

Traversal follows uses, never containment: if a method of a class is affected, the rest of the class
is not. The exception is a function, which depends on what it declares inside itself. Asking about a class or a file does include its members. A file that imports a symbol is a
direct dependent, and the traversal stops there. Limits on depth and size are always applied, and a
truncated answer says so.

## Decisions

**Python has its own extractor, and everything after it is shared.** The standard `ast` module gives the
structure, and plain names are resolved here with the scoping rules of Python. Pyright is only asked about
attributes, such as `order.save`, and only when the repository declares that name. On algo-quest this took
the analysis from 110 to 15 seconds. The graph, Git comparison, impact, risk, history, MCP server and dashboard
did not have to change.

**Messages are translated when they are shown.** Reports and the history stay in English, which coding agents
read. `i18n` recognises the pattern of each sentence and writes it in French. A test reads the source code and
fails when a message has no translation, so a new one cannot be forgotten. Pyright and TypeScript provide the
translations of their own errors.

**A commit is scanned in memory.** Its files are read from the object database and passed to the
extractor as an overlay over the repository. Nothing is checked out or written, and packages come from
the installed `node_modules`.

**A simulation asks the compiler, not only the graph.** The change is turned into text edits of one file,
held in memory. The repository is type-checked with and without them, and only the new errors are kept.
Errors that already exist, or that come from packages that are not installed, cancel out. The graph then
adds what the compiler cannot see: code that still compiles, but depends on what changed.

**Text supplied by the user is parsed before use.** A name, a type or a signature must be exactly that, so
that an edit cannot insert other code.

**The dashboard is a set of static files.** Next.js builds it once, and the Python server that answers its
requests also serves it. There is one process to start, one address, and no Node.js server. Its types are
generated from the API, and a test fails when they are out of date.

**The graph of an impact is a tree of evidence.** The change is on the left, with one column per step of
distance. Each component hangs from the one that leads to it on its nearest path, and tests are grouped by
file. Beyond 60 nodes the farthest are only listed: a picture of 1000 nodes explains nothing.

**Next.js compiles with WebAssembly when it must.** Windows Smart App Control blocks its native compiler. Its own
fallback tries to download the WebAssembly one and fails on Windows, so `prepare-compiler.mjs` puts the same
official package, installed by npm, where Next.js looks for it.

**Scans are reused when nothing that matters has changed.** The key covers sources, configuration, type
declarations, file names, options, installed packages and the extractor itself. Files are read and hashed on
every request, so a result is never older than the files. A second question about Hono takes about 5 seconds
instead of 45, most of it spent starting the program: the MCP server, which stays open, also keeps graphs in
memory.

**MCP answers are short, and say what they leave out.** An agent pays for every token. Lists are cut at a
limit, with the total and the number omitted. Unknown arguments are rejected, because a misspelt one would
silently change the question.

**Claude receives numbered facts and must cite them.** It sees neither source code nor the repository. Its
answer follows a schema, where each statement is either supported by facts or labelled a hypothesis. The
engine then removes any statement that names a file, line, symbol or fact it did not provide.

**The JavaScript SDK of Anthropic, not the Python one.** The Python SDK depends on an unsigned native module
that Windows Smart App Control blocks. The JavaScript SDK has none, and Node.js is already required.

**Changes are compared as symbols, not lines.** Each symbol has a fingerprint of its tokens, without
comments, layout or nested symbols. Moving or reformatting code is therefore not a change, and a changed
method does not count as a change of its class.

**Targets are recorded as positions, then matched to symbols.** Files of a monorepo are compiled by
several programs, whose objects cannot be compared. Positions can.

**The TypeScript compiler rather than Tree-sitter.** Tree-sitter sees names. Deciding that
`this.sql.save()` calls `SqlRepo.save` and not `Other.save` takes types, aliases and re-exports.
Guessing from names would break the rule that confirmed relationships are verified. Tree-sitter
still serves as an independent check, in `scripts/crosscheck.py`.

**TypeScript pinned to 6.0.3.** Version 7 no longer exports the `createProgram` API used here.
Moving to its new API is a later, separate task.

**A separate Node.js process.** The compiler is JavaScript, the rest of the engine is Python. They
exchange one JSON document over stdin and stdout, which also allows Node.js to be sandboxed.

**One compiler program per tsconfig.** Each file is compiled with the options of the nearest
`tsconfig.json` or `jsconfig.json`. If that file only delegates to references, the reference that
includes the file is used. This makes path aliases work in monorepos.

**Symbol identifiers without line numbers.** `src/order.ts#Order.markPaid` stays the same when code
moves inside a file, so later milestones can compare two versions of a repository.

| Form | Meaning |
|---|---|
| `file#Name` | Top-level declaration |
| `file#Parent.member` | Member of a class, interface, object or namespace |
| `file#outer>local` | Declared inside a function or block |
| `file#Name:type_alias` | Shares its name with a declaration of another kind |
| `file#Name~2` | Second declaration with the same name and kind |
