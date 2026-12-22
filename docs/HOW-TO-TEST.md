> **Language / Idioma / 语言:** **English** | [Português (PT-BR)](HOW-TO-TEST.pt-BR.md) | [简体中文 (ZH-CN)](HOW-TO-TEST.zh-CN.md)

# Complete Testing Guide — `llmops` (Step-by-Step from Scratch)

> This guide walks through generating the 90-day synthetic dataset, running the Python and TypeScript automated test/security suites, executing the CI Eval Gate and Red-Team suite, and running the performance benchmark.

---

## 0. Project Services Overview

Under `cases/llmops/services/`:
* **`eval-obs-engine` (Python 3.10 + `uv`):** synthetic telemetry generator, `Bronze → Silver` DOP pipeline, Eval Gate statistics (`Cohen's Kappa` + `McNemar`), ONNX Guardrails + PII redactor, and `SemanticCacheSoA`.
* **`llm-gateway` (TypeScript + `bun`):** TOP domain contracts, `PromptLifecycle`, `FinOpsBudgetManager`, `CircuitBreaker`, `guardrail-prefilter`, `FailureReplayEngine`, `@ts-model-checker/core` formal verification, and HTTP entrypoint.

---

## 1. Generate Synthetic Data, Golden Sets & ONNX Guardrail

From `cases/llmops/services/eval-obs-engine`:

```bash
cd cases/llmops/services/eval-obs-engine

# 1) Generate 400,000 spans (90 days), replay sessions, and Golden Sets
uv run llmops-engine generate --total-spans 400000

# 2) Run pure DOP Bronze -> Silver pipeline
uv run llmops-engine silver

# 3) Train TF-IDF + LogisticRegression and export injection_clf.onnx (66 KB)
uv run llmops-engine train-guardrail
```

*(Note: `--total-spans` is bounded to `[1, 5_000_000]` to prevent negative crashes or OOM.)*

---

## 2. Run the CI/CD Eval Gate, Red-Team & Trace Diagnostics

In the same `services/eval-obs-engine` directory:

```bash
# 1) Red-Team suite (600 holdout adversarial + PII + hard-negative cases)
uv run llmops-engine redteam

# 2) Eval Gate: v2_optimized must PASS (exit 0)
uv run llmops-engine eval-gate --baseline v1_baseline --candidate v2_optimized

# 3) Eval Gate: v2_regressed must FAIL (exit 2)
uv run llmops-engine eval-gate --baseline v1_baseline --candidate v2_regressed

# 4) Multi-turn hotspot diagnostics via DuckDB + DOP transformations
uv run llmops-engine trace-diagnostics --min-spans 200
```

---

## 3. Run All Automated Quality & Security Gates

### 3.1 Python (`services/eval-obs-engine`)

```bash
cd cases/llmops/services/eval-obs-engine
uv run ruff check src tests
uv run mypy --strict src tests
uv run lint-imports
uv run bandit -r src -q
uv run vulture src --min-confidence 80
uv run pytest --cov=src --cov-report=term-missing -v
```

*(In an offline/sandboxed environment without network access, pass `--offline` to `uv run`.)*

**What each check verifies:**
* `ruff check`: style, unused imports, and cyclomatic complexity (`C901 <= 10`).
* `mypy --strict`: full strict type checking across all `36` source/test files.
* `lint-imports`: verifies both DOP purity contracts (`domain` and `transformations` never import `effects` or `pandas`).
* `bandit` & `vulture`: SAST security scan (`0` alerts) and dead-code check (`0` findings).
* `pytest --cov=src`: runs all **26 tests** across `7` test modules requiring **`>= 80%`** coverage.

### 3.2 TypeScript (`services/llm-gateway`)

```bash
cd cases/llmops/services/llm-gateway
bun run typecheck
bun run test
```

**What each check verifies:**
* `bun run typecheck` (`tsc --noEmit`): enforces `strict: true`, `noUncheckedIndexedAccess`, `exactOptionalPropertyTypes`, and TOP branded-type invariants.
* `bun run test` (`vitest run`): runs **12 tests** across `5` test files (`fase0.top.test.ts`, `fase2.eval-gate.test.ts`, `guardrails.redteam.test.ts`, `fase4.tracing.replay.test.ts`, `fase5.formal-models.test.ts`), including `fast-check` property tests and `@ts-model-checker/core` TLA+ model checking.
* *(Optional selective TIA run: `bun run test:tia` runs only tests affected by Git changes.)*

---

## 4. Run the Performance & L3 Footprint Benchmark

After running `generate`, `silver`, and `train-guardrail`:

```bash
cd cases/llmops/services/eval-obs-engine
uv run python tests/bench_engine.py
```

This measures `GuardrailsOnnxEngine` latency (`p50`/`p95`/`p99` over `2,000` iterations), `SemanticCacheSoA` hot memory footprint (`MiB`) and lookup latency over `16,384` slots, FinOps cost reduction (`v1_baseline` vs `v2_optimized` across `400k` spans), and peak RSS (`MB`).
