# Change Blindspot

Know what a change will affect **before** you make it.

*[En français](README.fr.md)*

Change Blindspot builds verified knowledge about a Python, TypeScript or JavaScript repository with Pyright
and the TypeScript compiler, and gives it to developers and to Claude Code. The analysis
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
| 6. MCP server for Claude Code | **Done**, calls by Claude itself not yet observed |
| 7. Dashboard and demonstration | **Done** |

![A simulated change: what breaks, what depends on it, and the risk](docs/images/simulation.png)

Today the tool compares two versions symbol by symbol and explains what the change may affect, tests
included. It also predicts what a change would break before you write it, scores the
risk and recommends tests. Claude can explain the result, if you ask. Claude Code can
use all of it through MCP, and a dashboard shows it.

## Install

You need [uv](https://docs.astral.sh/uv/), Git, Node.js 22.13 or later, and a copy of this repository.

```
uv sync
npm ci --ignore-scripts --prefix src/change_blindspot/parser/extractor
npm ci --ignore-scripts --prefix src/change_blindspot/parser/pyright
uv run python -m change_blindspot doctor
```

For the dashboard:

```
npm ci --ignore-scripts --prefix dashboard
npm run build --prefix dashboard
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
| In Python | `simulate PATH compute_tax --signature "(amount: float, rate: float) -> float"` |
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

## Dashboard

```
uv run python -m change_blindspot dashboard PATH
```

It opens `http://127.0.0.1:8724/`, served from your computer to your computer only. Six pages: overview,
explorer, impact, simulator, history and settings. Everything they show comes from the engine, and every
analysis made from the command line or Claude Code appears in the history. `--port` and `--no-browser` do what
they say.

The [demonstration](docs/demo.md) is a guided tour of ten minutes.

## Languages

| | Read | Notes |
|---|---|---|
| Python | `.py` | Types come from Pyright. Annotated code gives the best results. pytest tests and fixtures are known |
| TypeScript | `.ts`, `.tsx`, `.mts`, `.cts` | The most precise |
| JavaScript | `.js`, `.jsx`, `.mjs`, `.cjs` | More calls stay unknown |

Messages are in French or English, after your system. Choose with `--lang fr`, with the variable
`BLINDSPOT_LANG`, or in the settings of the dashboard. When something unexpected happens, the message is short
and the details go to `~/.change-blindspot/crash.log`.

## Use from Claude Code

Install as above, then create `.mcp.json` at the root of the project you want to analyse, with the path of
your copy of Change Blindspot:

```json
{
  "mcpServers": {
    "change-blindspot": {
      "type": "stdio",
      "command": "uv",
      "args": ["run", "--project", "C:/path/to/change-blindspot", "python", "-m", "change_blindspot", "mcp"]
    }
  }
}
```

Start a new Claude Code session in that project and approve the server when asked. Then ask, for example:
"Before I make `rate` required in `computeTax`, what would break?" The `.mcp.json` of this repository lets you
try it here, on `tests/fixtures/sample-shop`.

| Tool | Answers |
|---|---|
| `scan_repository` | What is in this repository? |
| `get_dependencies` | Who uses this symbol, and what does it use? |
| `simulate_change` | What would stop compiling? |
| `analyze_impact` | What can my changes affect? |
| `recommend_tests` | Which tests should I run or write? |
| `explain_risk` | Why this score, and what is unknown? |

The tools only read. No API key is needed: Claude Code itself explains the results. To restrict the
directories they may read, set `BLINDSPOT_ALLOWED_ROOTS` in an `env` entry, separated by `;` on Windows and `:`
elsewhere.

## Develop

```
uv run python -m pytest
uv run ruff check .
npx pyright@1
uv run python scripts/crosscheck.py PATH
node scripts/crosscheck-references.cjs scan.json
uv run python scripts/crosscheck_changes.py PATH
uv run python scripts/crosscheck_simulation.py PATH TSCONFIG
uv run python scripts/crosscheck_python.py PATH
```

```
uv run python scripts/export_openapi.py && npm run types --prefix dashboard
npm test --prefix dashboard
npm run test:e2e --prefix dashboard
```

The first line updates the contract between the API and the dashboard. The end-to-end tests drive the built
dashboard in an installed Edge or Chrome.

The last five commands of the first block check the engine on any repository: declarations against Tree-sitter,
references against the "find all references" feature of TypeScript, changes against `git diff`, and simulations against
`tsc` and the `pyright` command on an edited copy.

## Read more

- [Demonstration](docs/demo.md)
- [Architecture](docs/architecture.md)
- [Methodology](docs/methodology.md)
- [Security and privacy](docs/security.md)
- [Limitations](docs/limitations.md)
