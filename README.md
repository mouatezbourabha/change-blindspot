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
| 2. Dependencies and graph | **Done** |
| 3. Git changes and impact analysis | **Done** |
| 4. Counterfactual simulation and risk | **Done** |
| 5. AI explanations and test recommendations | **Done**, explanations not yet tried with the real API |
| 6. MCP server for Claude Code | Not started |
| 7. Dashboard and demonstration | Not started |

Today the tool compares two versions symbol by symbol and explains what the change may affect, tests
included. It also predicts what a change would break before you write it, scores the
risk and recommends tests. Claude can explain the result, if you ask. There is no MCP server nor dashboard
yet.

## Install

You need [uv](https://docs.astral.sh/uv/), Git, Node.js 22.13 or later, and a copy of this repository.

```
uv sync
npm ci --ignore-scripts --prefix src/change_blindspot/parser/extractor
uv run python -m change_blindspot doctor
```

For explanations by Claude, which are optional:

```
npm ci --ignore-scripts --prefix src/change_blindspot/ai/client
```

## Use

```
uv run python -m change_blindspot simulate PATH SYMBOL --rename NAME
uv run python -m change_blindspot impact PATH
uv run python -m change_blindspot diff PATH
uv run python -m change_blindspot scan PATH
uv run python -m change_blindspot deps PATH SYMBOL
uv run python -m change_blindspot cycles PATH
```

`simulate` applies a change in memory and lists the code that would no longer compile, then everything
that depends on the target. Your files are not touched.

| Change | Example |
|---|---|
| Delete | `simulate PATH Order.markPaid --delete` |
| Rename | `simulate PATH computeTax --rename taxFor` |
| Signature | `simulate PATH computeTax --signature "(amount: number, rate: number)"` |
| Return type | `simulate PATH Repository.save --return-type "Promise<void>"` |
| Remove an import | `simulate PATH src/pricing/total.ts --remove-import ./tax` |

`simulate` and `impact` give a risk score from 0 to 100 with its reasons. It is a heuristic that helps
decide what to look at first, not the probability of a bug. `--critical PATTERN` marks modules where a
defect is costly.

`impact` starts from your uncommitted changes. It lists the symbols that changed, what depends on them,
the tests to run, and unchanged code that still uses something you removed. `diff` stops at the symbols
that changed.

| Option of `impact` and `diff` | Effect |
|---|---|
| `--base REF` | Old version, `HEAD` by default |
| `--head REF` | New version, the working tree by default |
| `--merge-base` | Start where the two versions diverged, as a pull request does |
| `--json FILE` | Write the full result (`-` for stdout) |

`impact PATH SYMBOL` answers the same question before you change anything.

### Explanations by Claude

Add `--explain` to `impact` or `simulate`. Everything else works without it, and without an account.

```
uv run python -m change_blindspot impact PATH --show-context
uv run python -m change_blindspot impact PATH --explain
```

`--show-context` prints what would be sent, and sends nothing. `--anonymous` replaces names and paths with
placeholders. `--language French` and `--model MODEL` do what they say. The default model is
`claude-opus-5-5`.

Requests are billed to your Claude Console organization. Either sign in with Anthropic's command line
tool (`ant auth login`), or create a key in the Console and set `ANTHROPIC_API_KEY`. Set it in the terminal
where you run this tool rather than for your whole account: Claude Code reads the same variable, and would
bill it too. Never write a key in a file of this project.

`SYMBOL` is an identifier, a file, or the end of a name: `Order.markPaid` or just `markPaid`. `deps`
shows what uses it, with the file and line that prove it. Add `--direction outgoing` for what it uses,
or `--depth 1` for direct links only.

Options of `scan`:

| Option | Effect |
|---|---|
| `--symbols` | List every symbol with its lines |
| `--json FILE` | Write the full result (`-` for stdout) |
| `--exclude PATTERN` | Leave out paths, gitignore-style; repeatable |
| `--no-gitignore` | Also scan files ignored by Git |

Try it on the sample repository:

```
uv run python -m change_blindspot deps tests/fixtures/sample-shop computeTax
```

It finds six dependents, up to the test three calls away. The expected symbols, imports and
dependencies of the whole sample are in [tests/fixtures/expected](tests/fixtures/expected).

## Develop

```
uv run python -m pytest
uv run ruff check .
npx pyright@1
uv run python scripts/crosscheck.py PATH
node scripts/crosscheck-references.cjs scan.json
uv run python scripts/crosscheck_changes.py PATH
uv run python scripts/crosscheck_simulation.py PATH TSCONFIG
```

The last four commands check the engine on any repository: declarations against Tree-sitter,
references against the "find all references" feature of TypeScript, changes against `git diff`, and simulations against `tsc` on an edited copy.

## Read more

- [Architecture](docs/architecture.md)
- [Methodology](docs/methodology.md)
- [Security and privacy](docs/security.md)
- [Limitations](docs/limitations.md)
