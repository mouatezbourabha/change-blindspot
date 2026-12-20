# Security and privacy

Nothing leaves the machine unless you use `--explain`. Without it, the tool makes no network request.

| Risk | Protection |
|---|---|
| Running code from the repository | Sources are parsed, never imported. tsconfig plugins are dropped. The compiler comes from this tool, never from the repository |
| Writing to the repository | The compiler has no write function, and Node.js runs under `--permission` with read access only |
| Running the Python of the repository | Pyright normally starts the interpreter it finds, perhaps one stored in the repository. Here it may not start any process |
| File names that come from a commit | Those that could lead out of the temporary directory are left out |
| Programs configured in Git | Diff drivers, filters, hooks and monitors can run commands. Only `rev-parse`, `merge-base`, `ls-tree` and `cat-file` are used, which run none of them |
| Fetching from a remote | Lazy fetching of missing objects is disabled |
| Reading outside the repository | Links are not followed, real paths are checked, and Node.js may read only the repository and the extractor |
| Code inserted through a simulation | Names, types and signatures are parsed and must be nothing else. The result is type-checked in memory, never run |
| Reading secrets | `.env*`, `secrets.*`, `credentials.*` and `*.secret.*` are never opened, even when imported |
| Planted binaries | A `node` or `git` executable found inside the repository is refused |
| Hostile environment | `NODE_OPTIONS` and other variables are not passed on |
| Scanning too much | Drive roots and the home directory are refused; file count, file size and time are limited |

## The MCP server

It communicates over STDIO only, and opens no port. Its six tools read; none of them writes to a repository,
runs its code or calls the Claude API. What a tool returns is read by Claude Code, and therefore sent to
Anthropic like the rest of your conversation: names, paths and signatures, but no source code.

Claude chooses the path to analyse. `BLINDSPOT_ALLOWED_ROOTS` limits it to some directories.

## The dashboard

| Risk | Protection |
|---|---|
| Access from the network | The server listens on 127.0.0.1 only |
| A web page open in the same browser | Requests must name this server as their host, which defeats DNS rebinding. Those that act need a header that another site cannot send, and no other origin is allowed |
| Being framed, or loading remote content | A content security policy forbids both. Fonts are included, and a test checks that no request leaves the machine |
| Sending data to Claude by mistake | Explanations are off until you allow them. Each one shows the exact facts first, and waits for a click |
| Credentials | The page never asks for a key and the server never returns one. It only says whether a variable is set |

Any program that runs under your account can use this server, as it could read your files directly.

## What is stored

`~/.change-blindspot/history.sqlite3` holds the last 200 analyses and 12 scans: names, paths, signatures and
compiler messages, without source code and without encryption. `BLINDSPOT_DATA` chooses another directory.
`--no-store` keeps nothing, and cannot be used with the MCP server, which needs it to find an analysis again.
The dashboard adds `settings.json`. Delete the directory to
erase everything.

## What `--explain` sends

One request to the Claude API, with the facts that `--show-context` prints and fixed instructions.

| | Default | `--anonymous` |
|---|---|---|
| Source code | Never | Never |
| Symbol names, test titles, relative paths, lines | Yes | Replaced by `symbol_1`, `file_2` |
| Signatures, compiler messages | Yes | No |
| Relations, depths, risk points | Yes | Yes |
| Absolute paths, file hashes, user name | Never | Never |

Text that looks like a secret, an e-mail address, a URL or a string literal is hidden, on a best effort basis:
check `--show-context` if names in your project are confidential. At most 60 facts are sent.

Credentials are read by Anthropic's SDK from the environment or its own sign-in. The tool never prints,
stores or logs them. Names from the repository are presented to Claude as data, and Claude has no tool: the
worst that a hostile name can do is to spoil the text of an explanation.

## What a result contains

Names, types, locations, import specifiers and file hashes, but no source code. Inferred literal
types are widened, so a function returning a constant string is reported as `string`. Declared types
are copied as written and may contain literals. `root` is an absolute path and can reveal a user name.

`BLINDSPOT_NODE` and `BLINDSPOT_GIT` select other binaries. `--json FILE` writes where you ask. With the
history, it is the only write the tool performs.
