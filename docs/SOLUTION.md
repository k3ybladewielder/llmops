> **Language / Idioma / 语言:** **English** | [Português (PT-BR)](SOLUTION.pt-BR.md) | [简体中文 (ZH-CN)](SOLUTION.zh-CN.md)

# Solution Architecture (`SOLUTION.md`) — `ds/cases/llmops`

> **Case 02:** LLMOps, Continuous Evaluation (Evals), Observability & Guardrails for the fictional Marketplace & Fintech Super-App **XYZ** (`refund_support`, `credit_assistant`, `merchant_ops`, `semantic_analytics`).

---

## 1. Hybrid Overview (TypeScript TOP + Python DOP/DOD)

The platform splits responsibilities by each runtime's strengths, linked via **shared JSON Schema contracts** under `contracts/` (`additionalProperties: false`):

| Layer | Service & Stack | Paradigms & Guarantees |
| :--- | :--- | :--- |
| **Runtime Gateway, FinOps, Resilience & Tracing** | `services/llm-gateway/` (`TypeScript strict: true`, `Bun`, `Zod`, `@ts-model-checker/core`) | **TOP:** Branded Types, Discriminated Unions, `Result<T, E>`, BFS/Tarjan proofs for `CircuitBreaker`, `TokenBudget`, and `PromptLifecycle` |
| **Continuous Evals, Observability & Numerical Core** | `services/eval-obs-engine/` (`Python 3.10`, `uv`, `Polars`, `DuckDB`, `SciPy`, `ONNX Runtime`, `Numba`) | **DOP:** Pure `domain/` and `transformations/` (`import-linter`, zero `pandas`) · **DOD:** L3-resident SoA Semantic Cache (`12 MiB`) and ONNX Guardrails `< 20 ms p99` |

---

## 2. Mapping the 5 Sub-Problems to the Solution

1. **Silent Regressions & Lack of Eval-Driven Development:**
   - Versioned Golden Sets (`1,200` cases split into `calibration`/`holdout`) + deterministic evaluators (`eval_metrics.py`) + judge calibration against human labels via **Cohen's Kappa** (`judge_calibration.py`) + paired A/B tests (**McNemar** and **Bootstrap**, `ab_stats.py`) + blocking `eval-gate` CLI in CI (`.github/workflows/eval-gate.yml`) coupled to `PromptLifecycle` FSM (`eval-gate-loader.ts`).
2. **Hallucinations, Prompt Injection & PII Leakage (LGPD):**
   - Length-capped Unicode **NFKC** + Format (`Cf`) stripping + NFD diacritic folding + mathematical Brazilian PII redactor (modulo-11 `CPF`, `CNPJ` incl. `XX.XXX.XXX/XXXX-XX`, Luhn `PAN`, `Pix` UUID, email, BR phone with zero false positives on Order IDs) + lightweight **ONNX Runtime** classifier (`injection_clf.onnx`, `66 KB`, `zipmap=False`) + commercial authority checks (`refund_support <= R$ 200`, `credit_assistant`) + Red-Teaming runner (`600` holdout cases).
3. **Unpredictable Multi-Turn & Tool-Calling Failures:**
   - OTel/Langfuse-compatible `buildValidatedSpan()` (`parent_span_id`, `tool_calls[]`, `TTFT`/`TPOT`) + `LocalTraceStore` + **`FailureReplayEngine`** (`failure-replay.ts`) replaying failed sessions deterministically with recorded mocks and exporting regression cases to the Golden Set, paired with `trace_analytics.py` + `trace-diagnostics` in Polars/DuckDB.
4. **Cost & Latency Explosion (Agentic FinOps):**
   - `ModelRouter` with tiering (`slm_local`, `mid_tier`, `frontier`) + `FinOpsBudgetManager` with atomic reservation/settlement (`remainingTokens >= 0`, `NaN`-safe, idempotent per `leaseId`) + **`SemanticCacheSoA`** (`float32[16384, 64]` = `4.25 MiB` L3-resident, isolated by `(domain_id, prompt_version, scope_key)` + TTL, parallel Numba cosine search).
5. **Production Resilience & Hardening:**
   - `ResilienceOrchestrator` with **Circuit Breaker** (`Closed → Open → HalfOpen`), multi-provider **Fallback Chain**, graceful degradation, and `Zod` validation of Structured Outputs, exhaustively verified via **`@ts-model-checker/core`**.

---

## 3. Verified Invariant Theorems (TOP)

* **T1 (DOP Purity):** `import-linter` keeps `2/2` contracts forbidding `effects` and `pandas` in `domain/` and `transformations/`.
* **T2 (Eval Gate):** `PromptLifecycleEvalGate` (**PASSED**, 6 states) + `evaluatePrompt()` prevent promotion to `Production` without an approved `EvalGateReport` matching `domainId`.
* **T3 (Safety & Authority):** `GuardrailsOnnxEngine` + `pii_redactor.py` prove `100%` valid PII redaction and `0%` false positives on Order IDs (via `Hypothesis`).
* **T4 (FinOps & Isolation):** `FinOpsBudgetCache` (**PASSED**, 16 states) + `fast-check` prove `remainingTokens ∈ [0, dailyLimitTokens]` and zero cross-domain/cross-prompt/cross-scope/expired cache hits.
* **T5 (Resilience):** `CircuitBreakerFallback` (**PASSED**, 13 states) + `fast-check` prove zero direct sends in `OPEN` before cooldown and deadlock-free termination.

---

## 4. Local-First → Cloud Evolution (`docker-compose.yml`)

The POC runs **100% Local-First** within `~5–7 GiB` free RAM (Polars/DuckDB/Parquet `zstd`, JSONL, in-memory SoA, CPU ONNX). For Cloud/Staging, [docker-compose.yml](../docker-compose.yml) runs `Langfuse + ClickHouse + PostgreSQL + Redis + Prometheus + Grafana` + both `@sha256`-pinned services (with optional `litellm-proxy` under the `optional-litellm` profile).
