> **Language / Idioma / 语言:** **English** | [Português (PT-BR)](SOLUTION.pt-BR.md) | [简体中文 (ZH-CN)](SOLUTION.zh-CN.md)

# Solution Architecture (`SOLUTION.md`) — `ds/cases/llmops`

> **Case 02:** LLMOps, Continuous Evaluation (Evals), Observability & Guardrails for the fictional Brazilian Marketplace & Digital Account Super-App **XYZ** (`refund_support`, `credit_assistant`, `merchant_ops`, `semantic_analytics`).

---

## 1. The Business Problem

### 1.1 Empirical Market Evidence & Company Context (**XYZ**)
Before writing code, an empirical analysis of **856 engineering job descriptions** across **464 companies** (`14` industry verticals) showed that **LLMOps, Continuous Evaluation (Evals), Observability & Guardrails (`LLMOPS_EVALS_GUARDRAILS`)** tied for **#1 overall demand**: **157 roles (18.3%)** across **115 unique companies** (concentrated in AI Engineering: `143` AI Engineer, `9` Hybrid, `3` DS, `2` Other). Excluding generalist consultancies, the top product verticals reporting this pain are **Financial Services & Fintech (#1, 15 roles)**, **EdTech / B2B SaaS (#2, 13 roles)**, and **Retail, Foodtech & Marketplaces (#3, 8 roles)**.

The fictional company **XYZ** materializes the intersection of those verticals as a hyperscale Brazilian **Marketplace & Digital Bank / Fintech Super-App**:
* **200 million LLM interactions / month** across customer care, PJ merchant support, credit underwriting, and internal analytics;
* **65 million connected end-users** and **600,000 partner merchants** across **2,000 Brazilian cities**;
* **Core Maturity Bottleneck:** Launching an LLM chatbot prototype took one afternoon; operating it at `200M/month` without Eval-Driven Development, sub-20 ms guardrails, multi-turn tracing, FinOps, and resilience led to **silent quality drops, legally binding policy hallucinations, LGPD exposure, high MTTR, and runaway frontier model costs**.

### 1.2 Hardware & Realism Constraint (Local-First POC)
All benchmarks and development ran locally on commodity hardware ([MACHINE.md](../.docs/MACHINE.md): `Intel Core i5-1235U`, `12` logical threads, `12 MiB` L3 cache, **`~5–7 GiB` free RAM**, **no dedicated GPU**). Using **Faithful Statistical Downscaling**, the platform mirrors exact production contracts (`contracts/*.schema.json`), ZSTD Parquet layouts, L3 SoA memory geometry, and ONNX graphs over **400,000 synthetic spans / 90 days** across `12` Brazilian regional clusters — without running heavy `pandas` or GPU containers in the local POC.

---

## 2. Sub-Problems & Implemented Solutions

### Sub-Problem 1: Silent Prompt Regressions & Lack of Eval-Driven Development
* **Problem:** Product squads tweaked system prompts, swapped model versions, or changed retrievers without versioned *golden sets*, calibrated *LLM-as-a-Judge* scoring, or statistical A/B CI gates. Drops in JSON Schema adherence or eligibility accuracy only surfaced days later through customer complaints.
* **Solution:**
  * Versioned, zero-overlap Golden Sets (`golden_eval_v1.jsonl` split strictly into `300 calibration` + `900 holdout` cases in `golden_sets_io.py`).
  * Human-label judge calibration via **Cohen's Kappa** (`judge_calibration.py`, enforcing `kappa >= 0.75`) plus deterministic evaluators (`eval_metrics.py`: JSON adherence, exact tool-call F1, and monetary numeric faithfulness).
  * Exact paired two-sided **McNemar test** & **Bootstrap CI** (`ab_stats.py`) wired into the `llmops-engine eval-gate` CLI and [.github/workflows/eval-gate.yml](../.github/workflows/eval-gate.yml), verified at compile time by the branded `PromptLifecycle` state machine (`prompt-lifecycle.ts`, validating `domainId` and `candidatePromptVersion` via `Zod` before minting `Symbol`-sealed `EvalGateEvidence`).
* **Measured Outcome:** `Kappa = 0.823009` (`>= 0.75`); **`v2_optimized`** (`95.0%` vs `88.56%`, `p = 0.0`, `schema = 98.33%`, `hallucination = 0.0`) passes (`exit 0`), while **`v2_regressed`** (`83.33%`, `p = 6.4e-05`, `hallucination = 16.67%`) is automatically blocked (`exit 2`).

### Sub-Problem 2: Hallucinations, Prompt Injection & PII Leakage (LGPD)
* **Problem:** Tool-using agents suffered direct/indirect prompt injections (including NFKC homoglyphs, invisible Unicode format characters, and Portuguese accents), unauthorized commercial promises (e.g., promising **R$ 850.00** refunds or guaranteed credit limit hikes), and raw Brazilian PII (**CPF, CNPJ, Pix keys, PAN cards, email, phone**) leaking to external LLM APIs — while naive regexes caused false positives on legitimate 11-digit Order IDs.
* **Solution:**
  * **TypeScript Fast Prefilter (`guardrail-prefilter.ts`) + HTTP Inspection (`index.ts`):** Bounds text (`16,384` chars), normalizes `NFKC`, strips all Unicode `Cf` format chars, folds `NFD` combining diacritics, parses Brazilian/EN currency thousands (`R$ 1.500,00`), enforces domain limits (`refund_support <= R$ 200.00`, `credit_assistant` ban), and inspects **every** turn in multi-turn conversations.
  * **Python ONNX + PII Guardrails (`guardrails_onnx.py`, `pii_redactor.py`, `api.py`):** Thread-locked `TF-IDF + LogisticRegression` classifier exported via `skl2onnx` (`injection_clf.onnx`, `66 KB`), mathematical modulo-11 CPF/CNPJ (including `XX.XXX.XXX/XXXX-XX`) + Luhn PAN + Pix UUID redaction with zero false positives on 11-digit Order IDs, server-forced `has_verified_tool_approval=False`, and continuous `600`-case holdout Red-Teaming (`redteam.py`).
* **Measured Outcome:** **`100%`** adversarial block rate, **`100%`** PII redaction, **`0%`** hard-negative Order ID false positives, and **`0.1653 ms p50` / `0.6516 ms p99`** CPU latency (`30×` faster than the `< 20 ms p99` ceiling).

### Sub-Problem 3: Unpredictable Multi-Turn & Tool-Calling Failures
* **Problem:** In 4–10 turn agent sessions chaining internal APIs (`lookup_order`, `issue_refund`, `query_semantic_metric`), intermittent tool-argument errors, context drift, or hallucination loops could not be reproduced locally, driving high MTTR and recurring incidents.
* **Solution:**
  * **Structured OTel/Langfuse Tracing (`tracer.ts`, `trace-store.ts`):** Emits contract-validated spans (`TraceSpanSchema`) with `trace_id`, `span_id`, `parent_span_id`, `prompt_version`, `TTFT`, `TPOT`, `tool_calls[]`, and Zod-validated `RecordedSessionSchema` JSONL replay logs.
  * **Deterministic Failure Replay (`failure-replay.ts`) + Polars/DuckDB Diagnostics (`trace_analytics.py`):** `llmops-engine trace-diagnostics` ranks multi-turn failure hotspots automatically, while `replayFailedSession()` replays failing traces offline using recorded tool mocks and exports incidents straight into permanent `holdout` Golden Set regression tests (`exportFailureToGoldenCase()`).
* **Measured Outcome:** Automatically isolated the top 4 multi-turn hotspots (`refund_support` + `v2_regressed` at turns `2..5`, up to `15.86%` hallucination and `18.74%` tool errors) and converted failures deterministically without live API calls.

### Sub-Problem 4: Token Cost & Latency Explosion (*Agentic FinOps*)
* **Problem:** Sending high-volume repetitive merchant queries (*"D+1 settlement schedule"*) to slow, expensive *frontier* models destroyed unit margins and inflated `TTFT`/`TPOT` across `200M/month` interactions.
* **Solution:**
  * **FinOps Gateway (`model-router.ts`, `finops-budget.ts`):** Dynamic tiering (`slm_local` / `mid_tier` / `frontier`) with client `requested_tier` override disabled by default and atomic per-domain token leases (`reserveTokens` / `settleTokens`, immune to `NaN` poisoning and double-settlement).
  * **L3-Resident SoA Semantic Cache (`semantic_cache_soa.py`):** Packs `16,384 × 64` normalized `float32` embeddings + `uint8 domain_codes`, `uint16 prompt_ids` (with reclamation), `uint64` `blake2b` `scope_hashes`, and server-clock `expires_at_ms` into contiguous memory searched in parallel via **Numba `@njit(parallel=True)`** under `threading.RLock`.
* **Measured Outcome:** **`4.2500 MiB`** hot footprint (inside `12 MiB` L3), **`4.68 ms p50`** cache lookup (`100%` hit rate in benchmark), and **`63.32%` cost reduction** (`$4.5901 → $1.6838` per 1k spans).

### Sub-Problem 5: Missing Production Resilience & Edge Hardening
* **Problem:** Upstream LLM `429`/`503` outages cascaded to `65M` users due to missing circuit breakers, fallbacks, strict API contracts, and adversarial hardening across HTTP/files/containers.
* **Solution:**
  * **Circuit Breaker & Fallbacks (`resilience.ts`, `circuit-breaker.ts`):** `Closed → Open → HalfOpen` state machine, exponential retry with jitter, multi-provider fallback chain, and `.strict()` Zod/Pydantic schemas.
  * **Exhaustive Formal Verification (`@ts-model-checker/core`) & 4-Pass Security Audits (`/security-audit` `run-1` → `run-4`):** Formal TLA+ proofs across all reachable states plus fail-closed `X-Internal-Token` (`timingSafeEqual`/`hmac.compare_digest`), HTTP Slowloris timeouts, `O_NOFOLLOW` file confinement, non-root `@sha256`-pinned Dockerfiles, and fail-closed `LLMOPS_REQUIRE_ONNX=1`.
* **Measured Outcome:** `CircuitBreakerFallback` (`13` states), `FinOpsBudgetCache` (`16` states), and `PromptLifecycleEvalGate` (`6` states) all **PASSED** TLA+ checks; **0 confirmed vulnerabilities** remain after PR #8 and PR #9.

---

## 3. Verified Invariant Theorems (TOP) & Local-First → Cloud

* **T1 (DOP Purity):** `import-linter` keeps `2/2` contracts forbidding `effects` and `pandas` in `domain/` and `transformations/`.
* **T2 (Eval Gate):** `PromptLifecycleEvalGate` + `evaluatePrompt()` make unvalidated promotion to `Production` unrepresentable at compile time.
* **T3 (Safety & Authority):** `GuardrailsOnnxEngine` + `pii_redactor.py` prove `100%` valid PII redaction and `0%` false positives on Order IDs via `Hypothesis`.
* **T4 (FinOps & Isolation):** `FinOpsBudgetCache` + `fast-check` prove `remainingTokens ∈ [0, dailyLimitTokens]` and zero cross-domain/cross-prompt/cross-scope/expired cache hits.
* **T5 (Resilience):** `CircuitBreakerFallback` + `fast-check` prove zero direct sends while `OPEN` before cooldown and deadlock-free termination.

For Cloud/Staging, [docker-compose.yml](../docker-compose.yml) wires `Langfuse + ClickHouse + PostgreSQL + Redis + Prometheus + Grafana` + both `@sha256`-pinned services (with optional `litellm-proxy`) by swapping only adapters in `effects/` ([HOW-SCALE-TO-CLOUD.md](HOW-SCALE-TO-CLOUD.md)).
