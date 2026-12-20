# Change Blindspot

Know what a change will affect **before** you make it.

Change Blindspot builds verified knowledge about a TypeScript or JavaScript repository with the
TypeScript compiler, and will expose it to developers and to Claude Code through MCP. The analysis
is deterministic and local. It needs no AI, never runs the code it reads, and reports what it
cannot resolve instead of guessing.

## Status

| Milestone | State |
|---|---|
| 1. Scanner and symbols | **Done** |
| 2. Dependencies and graph | Not started |
| 3. Git changes and impact analysis | Not started |
| 4. Counterfactual simulation and risk | Not started |
| 5. AI explanations and test recommendations | Not started |
| 6. MCP server for Claude Code | Not started |
| 7. Dashboard and demonstration | Not started |

Today the tool scans a repository and lists its symbols, imports and exports. It does not yet
compute impacts.

## Install

You need [uv](https://docs.astral.sh/uv/), Node.js 22.13 or later, and a copy of this repository.

```
uv sync
npm ci --ignore-scripts --prefix src/change_blindspot/parser/extractor
uv run python -m change_blindspot doctor
```

## Use

```
uv run python -m change_blindspot scan PATH
```

| Option | Effect |
|---|---|
| `--symbols` | List every symbol with its lines |
| `--json FILE` | Write the full result (`-` for stdout) |
| `--exclude PATTERN` | Leave out paths, gitignore-style; repeatable |
| `--no-gitignore` | Also scan files ignored by Git |

Try it on the sample repository:

```
uv run python -m change_blindspot scan tests/fixtures/sample-shop --symbols
```

It reports 15 files, 43 symbols and 29 imports, two of them deliberately unresolved. The full
expected result, written by hand, is in [tests/fixtures/expected](tests/fixtures/expected).

## Develop

```
uv run python -m pytest
uv run ruff check .
npx pyright@1
uv run python scripts/crosscheck.py PATH
```

`crosscheck.py` compares the engine with Tree-sitter, an independent parser, on any repository.

## Read more

- [Architecture](docs/architecture.md)
- [Methodology](docs/methodology.md)
- [Security and privacy](docs/security.md)
- [Limitations](docs/limitations.md)
