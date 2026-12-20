# Architecture

```
repository (read-only)
   |
   v
scanner/     Python    selects files, hashes them, reports what it leaves out
   |
   v
parser/      Python    starts the extractor and validates its output
  extractor/ Node.js   TypeScript compiler: symbols, imports, references
   |
   v
engine.py    scan_repository() -> ScanResult
   |
   v
graph/       DependencyGraph(scan): lookup, traversal, paths, cycles
   |
   v
cli.py       (later: MCP server and local HTTP API, on the same functions)
```

`models.py` holds every data contract as an immutable Pydantic model that rejects unknown fields.

## The graph

Nodes are files and symbols, tests included. In JavaScript a module is a file, so there is no separate
module node. An edge goes from the dependent to what it depends on, and carries its relation, lines,
detection method and status. NetworkX stores it; `DependencyGraph` is the only code that knows.

Traversal follows uses, never containment: if a method of a class is affected, the rest of the class
is not. Asking about a class or a file does include its members. A file that imports a symbol is a
direct dependent, and the traversal stops there. Limits on depth and size are always applied, and a
truncated answer says so.

## Decisions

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
