# League Meta Lab — Engineering Rules

Always-on repository rules for both humans and coding agents.

## 1. Abstraction & Simplicity Discipline
- **Question every big-picture abstraction** before keeping or adding it. Every layer, wrapper, repository interface, cache, helper class, or config indirection must pay for itself immediately.
- **Prefer flat, direct data flow.** Inline single-use helpers and remove pass-through abstractions.
- **Ruthlessly cut branches and LOC (target 2–4× simpler):** simplify nested conditionals, collapse duplicate code paths, and delete dead code, unused fallbacks, and obsolete compatibility layers instead of preserving them.

## 2. Strict Typing & Discriminated Unions
- **TypeScript (`frontend/`):**
  - Keep `strict: true` and `noUncheckedIndexedAccess: true`.
  - Zero `any` and no unsafe type assertions (`as Foo`) to silence the compiler.
  - Replace multi-boolean UI/async state bags (`isLoading`, `isError`, `data`, etc.) with discriminated unions:
    ```ts
    type AsyncState<T> =
      | { status: "loading" }
      | { status: "error"; error: string }
      | { status: "ready"; data: T };
    ```
  - Use exhaustive `switch` statements with a `never` check so adding a variant fails compilation if unhandled.
- **Python (`backend/`):**
  - Annotate all function parameters and return types.
  - Avoid untyped `dict[str, Any]` bags where a `TypedDict`, `dataclass`, Pydantic model, or `Literal` union fits.
  - Model state and variant data with `Literal`-tagged discriminated unions (`Annotated[..., Field(discriminator=...)]` or `match` + `typing.assert_never`).

## 3. Deterministic AI Linting Rules
Prefer compiler and linter errors over prose instructions:
- **Python (`ruff` + `mypy`/`pyright`):**
  - Select rules: `E`, `F`, `I`, `UP`, `B`, `SIM`, `C90` (McCabe complexity ≤ 10), `PLR` (branch/arg/statement limits), `BLE` (forbid blind `except Exception`), `TRY`, `ANN` (annotations), and `S` (security).
  - Forbid bare `# noqa` or `# type: ignore` comments; every suppression requires a specific error code and short reason.
- **TypeScript (`tsc` + ESLint):**
  - Enforce `@typescript-eslint/no-explicit-any`, `@typescript-eslint/switch-exhaustiveness-check`, and `@typescript-eslint/no-unnecessary-condition`.
  - Enforce a cognitive/cyclomatic complexity cap (≤ 10–15).
  - Forbid bare `eslint-disable` comments without a specific rule name and description.

## 4. Verification & Testing
- **Follow [TESTS.md](TESTS.md)** whenever creating, modifying, or reviewing tests. Read it before touching any test file so every test validates meaningful behaviour, invariants, or contracts without brittle assertions, order dependence, or false positives.
- After code changes, run type-checking, linting, and tests and **fix all reported errors** rather than suppressing them or widening types.
