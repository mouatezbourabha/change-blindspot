# Demonstration

Ten minutes, from a fresh copy, on the sample repository. Every result below is checked by an automated
test, so what you see should be the same.

## 1. Prepare

Follow the installation in the [README](../README.md), dashboard included. Then make a copy of the sample
that has a history:

```powershell
Copy-Item -Recurse tests/fixtures/sample-shop $HOME/blindspot-demo
git -C $HOME/blindspot-demo init -q
git -C $HOME/blindspot-demo add -A
git -C $HOME/blindspot-demo commit -q -m "First version"
```

The shop computes a price with a tax, and saves orders through a `Repository` interface.

## 2. Ask before changing

> We want `Repository.save` to become asynchronous. What breaks?

```powershell
uv run python -m change_blindspot simulate $HOME/blindspot-demo Repository.save --return-type "Promise<void>"
```

- **Would no longer compile (2)**: `MemoryRepository.save`, at `memory.ts:7`, and a test, at
  `checkout.test.ts:9`.
- **Uses that the compiler accepts (1)**: `CheckoutService.checkout`, at `checkout.ts:17`. It calls `save`
  without waiting. The compiler says nothing, and an order could be confirmed before it is saved. This is the
  blind spot.

No file was touched: `git -C $HOME/blindspot-demo status` is clean.

## 3. Change, then check

In `src/pricing/tax.ts`, replace `rate: number = TAX_RATE` with `rate: number`. Then:

```powershell
uv run python -m change_blindspot impact $HOME/blindspot-demo
```

- The change is named in terms of code: *parameter rate became required*, incompatible.
- `calculateTotal` is affected directly, `CheckoutService.checkout` through it, with the lines that prove it.
- Three tests to run, in two files.
- A risk of 25 out of 100, with the points of each factor.

Add a comment anywhere instead, and nothing is affected: layout is not a change.

## 4. See it

```powershell
uv run python -m change_blindspot dashboard $HOME/blindspot-demo
```

1. **Analyse my uncommitted changes** draws what you have just read, from left to right.
2. Select `CheckoutService.checkout` in the graph: its chain of evidence opens below.
3. In **Simulator**, choose `Repository.save` and redo step 2. What breaks is outlined in red.
4. In **Explorer**, the first page lists the import cycle between `customer.ts` and `order.ts`.

## 5. Let Claude Code ask

Open this repository in Claude Code, approve the `change-blindspot` server, and ask:

> With change-blindspot, what would break in tests/fixtures/sample-shop if the parameter rate of computeTax
> became required?

Claude should call `simulate_change`, and name `calculateTotal` at `total.ts:11`.

## Questions to expect

**Why not let a language model read the code?** It would be plausible rather than verified. Here the compiler
establishes the links, and the model only explains facts that it must cite.

**How do you know it is right?** Four scripts compare it with other tools on Express, Zustand and Hono.
The strongest one makes 36 real changes and compiles them: all 2252 errors were predicted, and no other. See
[methodology](methodology.md).

**What does it miss?** Behaviour, and whatever JavaScript decides at run time. In Express, 2792 calls cannot be
resolved. They are counted and listed. See [limitations](limitations.md).
