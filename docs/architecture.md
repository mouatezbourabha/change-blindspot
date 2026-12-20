# Architecture

```
repository (read-only)
   |
   v
scanner/     Python    selects files, hashes them, reports what it leaves out
   |
   v
parser/      Python    starts the extractor and validates its output
  extractor/ Node.js   TypeScript compiler: symbols, exports, resolved imports
   |
   v
engine.py    scan_repository() -> ScanResult
   |
   v
cli.py       (later: MCP server and local HTTP API, on the same functions)
```

`models.py` holds every data contract as an immutable Pydantic model that rejects unknown fields.

## Decisions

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
