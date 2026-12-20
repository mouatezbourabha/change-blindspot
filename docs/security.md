# Security and privacy

Nothing leaves the machine: the tool makes no network request.

| Risk | Protection |
|---|---|
| Running code from the repository | Sources are parsed, never imported. tsconfig plugins are dropped. The compiler comes from this tool, never from the repository |
| Writing to the repository | The compiler has no write function, and Node.js runs under `--permission` with read access only |
| Programs configured in Git | Diff drivers, filters, hooks and monitors can run commands. Only `rev-parse`, `merge-base`, `ls-tree` and `cat-file` are used, which run none of them |
| Fetching from a remote | Lazy fetching of missing objects is disabled |
| Reading outside the repository | Links are not followed, real paths are checked, and Node.js may read only the repository and the extractor |
| Code inserted through a simulation | Names, types and signatures are parsed and must be nothing else. The result is type-checked in memory, never run |
| Reading secrets | `.env*`, `secrets.*`, `credentials.*` and `*.secret.*` are never opened, even when imported |
| Planted binaries | A `node` or `git` executable found inside the repository is refused |
| Hostile environment | `NODE_OPTIONS` and other variables are not passed on |
| Scanning too much | Drive roots and the home directory are refused; file count, file size and time are limited |

## What a result contains

Names, types, locations, import specifiers and file hashes, but no source code. Inferred literal
types are widened, so a function returning a constant string is reported as `string`. Declared types
are copied as written and may contain literals. `root` is an absolute path and can reveal a user name.

`BLINDSPOT_NODE` and `BLINDSPOT_GIT` select other binaries. `--json FILE` writes where you ask, and is the only
write the tool performs.
