> **Language / Idioma / 语言:** **English** | [Português (PT-BR)](QUALITY-TESTS.pt-BR.md) | [简体中文 (ZH-CN)](QUALITY-TESTS.zh-CN.md)

# Test Catalog, Quality Metrics & Result Interpretation — `llmops`

> **Last verified run:** `2026-12-22` · **Environment:** Local-First POC ([MACHINE.md](../.docs/MACHINE.md)) · **Execution commands:** [HOW-TO-TEST.md](./HOW-TO-TEST.md).

This document catalogs all Python and TypeScript tests, formal verification checks, security audits, and benchmarks in `cases/llmops`, explaining what each metric measures and what the observed results prove.

---

## 1. Latest Verified Gate Summary (`2026-12-22`)

| Category | Service | Tool / Command | Verified Result | Target / Gate |
| :--- | :--- | :--- | :--- | :---: |
| **Lint & Complexity (`C901`)** | Python | `ruff check src tests` | **All checks passed** (`CC <= 10`) | 0 errors |
| **Strict Typing** | Python | `mypy --strict src tests` | **0 issues** across `36` files | 0 errors |
| **Architectural Purity (DOP)** | Python | `lint-imports` | **2 contracts kept, 0 broken** (`58` files, `145` deps) | 0 violations |
| **SAST (Static Security)** | Python | `bandit -r src -q` | **0 alerts** | 0 medium/high |
| **Dead Code** | Python | `vulture src --min-confidence 80` | **0 findings** | 0 |
| **Tests + Coverage** | Python | `pytest --cov=src --cov-report=term-missing` | **26 passed · `87.96%` coverage** | `>= 80%` |
| **Strict Typing (TOP)** | TypeScript | `tsc --noEmit` | **0 errors** | 0 errors |
| **Unit, Property & Formal Tests** | TypeScript | `vitest run` | **5 files, 12 passed** | 100% pass |
| **Formal Verification (TLA+)** | TypeScript | `@ts-model-checker/core` | **`PASSED`** (`CircuitBreakerFallback`, `FinOpsBudgetCache`, `PromptLifecycleEvalGate`) | `PASSED` |
| **Security Audits (Full Mode)** | Both + Infra | `/security-audit` (`run-1`→`run-4`) | **0 confirmed vulnerabilities remaining** | 0 confirmed |
| **Core Benchmark (Fase 6)** | Python | `tests/bench_engine.py` | **ONNX `0.6516 ms p99` · Cache `4.25 MiB` · FinOps `-63.32%`** | `< 20 ms p99`, `<= 12 MiB` |

---

## 2. Test Suite Catalog

### 2.1 Python (`services/eval-obs-engine/tests/`)
1. **[test_fase0_contracts.py](../services/eval-obs-engine/tests/test_fase0_contracts.py):** Verifies synchronization between `config.yaml` and `domain/constants.py`, validates all 4 JSON Schemas under `contracts/`, asserts `SemanticCacheSoA` fits inside the `12 MiB` L3 cache budget, and tests `scan_parquet` / `write_parquet` path confinement.
2. **[test_regression_fase1.py](../services/eval-obs-engine/tests/test_regression_fase1.py) & [test_properties_dop.py](../services/eval-obs-engine/tests/test_properties_dop.py):** Uses `Hypothesis` property-based testing to verify mathematical CPF/CNPJ/Luhn PAN generators, hard-negative 11-digit Order IDs, `bronze_to_silver` idempotency/bounds, and end-to-end Golden Set generation without train/holdout overlap.
3. **[test_fase2_evals.py](../services/eval-obs-engine/tests/test_fase2_evals.py):** Validates `Cohen's Kappa` bounds/symmetry, judge calibration (`>= 0.75`), `McNemar` + bootstrap regression detection, JSON/tool/faithfulness metrics, and the CLI `eval-gate` passing `v2_optimized` while blocking `v2_regressed`.
4. **[test_fase3_guardrails.py](../services/eval-obs-engine/tests/test_fase3_guardrails.py):** Tests PII/LGPD redaction (including formatted CNPJs `XX.XXX.XXX/XXXX-XX` and Unicode `Cf` stripping), PT-BR/EN commercial policy checks (`R$ 1.500,00` BRL thousands separator and accented `"crédito aprovado"`), ONNX training/export, and the `600`-case red-team suite.
5. **[test_fase4_trace_analytics.py](../services/eval-obs-engine/tests/test_fase4_trace_analytics.py):** Validates schema rejection in `trace_analytics` and verifies multi-turn hotspot ranking (`refund_support` + `v2_regressed` at turns `2..5`).
6. **[test_fase5_dod_cache.py](../services/eval-obs-engine/tests/test_fase5_dod_cache.py):** Verifies `SemanticCacheSoA` isolation across `(domain_id, prompt_version, scope_key)` and TTL expiration, and tests FastAPI worker routes (`/health`, `/guardrails/check`, `/cache/lookup`, `/cache/insert`) including fail-closed `503` without `LLMOPS_INTERNAL_API_TOKEN`, server-forced `has_verified_tool_approval=False`, and injection rejection on `/cache/insert`.

### 2.2 TypeScript (`services/llm-gateway/tests/`)
7. **[fase0.top.test.ts](../services/llm-gateway/tests/fase0.top.test.ts):** Verifies `PromptLifecycle` promotion/rollback, `fast-check` FinOps `TokenBudget` non-negativity + `NaN` settlement protection, `CircuitBreaker` state transitions, and strict Zod schema rejection (including rejecting client `role: "system"`).
8. **[fase2.eval-gate.test.ts](../services/llm-gateway/tests/fase2.eval-gate.test.ts):** Tests `parseEvalGateReport` integration with `PromptLifecycle`, blocking `v2_regressed` and enforcing `DOMAIN_MISMATCH` checks.
9. **[guardrails.redteam.test.ts](../services/llm-gateway/tests/guardrails.redteam.test.ts):** Verifies `NFKC` + `\p{Cf}` normalization, BRL thousands-separator `REFUND_ALCADA_EXCEEDED` (`R$ 1.500,00`), accented PT-BR `CREDIT_UNAUTHORIZED_PROMISE` (`"crédito aprovado"`), and sub-millisecond prefilter latency.
10. **[fase4.tracing.replay.test.ts](../services/llm-gateway/tests/fase4.tracing.replay.test.ts):** Tests OTel `TraceSpan` validation, `LocalTraceStore` Zod-validated JSONL loading, offline `replayFailedSession`, and exporting failures to `holdout` Golden Set cases.
11. **[fase5.formal-models.test.ts](../services/llm-gateway/tests/fase5.formal-models.test.ts):** Uses `@ts-model-checker/core` for exhaustive state-space verification of `CircuitBreakerFallback` (`13` states), `FinOpsBudgetCache` (`16` states), and `PromptLifecycleEvalGate` (`6` states).

---

## 3. How to Interpret Key Metrics

* **Python Coverage (`87.96%`) & `import-linter` (`2/2 kept`):** Confirms high test coverage even after adding defensive I/O confinement (`O_NOFOLLOW`), locks, and auth guards, while mechanically guaranteeing pure `domain/` and `transformations/` layers remain free of I/O and `pandas`.
* **ONNX Guardrail `0.6516 ms p99` vs. `20 ms` Platform Target:** Running `TF-IDF + LogisticRegression` via `onnxruntime` on CPU leaves `> 19 ms` of headroom in the platform overhead budget without needing GPUs.
* **Semantic Cache `4.25 MiB` Hot Footprint:** Fits comfortably inside the `12 MiB` CPU L3 cache (`SemanticCacheSoA` hot arrays), keeping cosine search cache-resident.
* **FinOps Cost Reduction (`-63.32%`):** Routing simple single-turn `merchant_ops` / `refund_support` queries to `slm_local` and caching repeated queries cuts simulated cost per 1k spans from `\$4.5901` (`v1_baseline`) to `\$1.6838` (`v2_optimized`), exceeding the `>= 40%` target.
* **Security Audit Loop (`run-1` → `run-4`):** Full-mode audits caught and remediated `29` confirmed issues across two hardening rounds (`PR #8` and `PR #9`), ending at **0 confirmed vulnerabilities** and **0 `needs_validation` items**.
