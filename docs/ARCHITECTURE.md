> **Language / Idioma / 语言:** **English** | [Português (PT-BR)](ARCHITECTURE.pt-BR.md) | [简体中文 (ZH-CN)](ARCHITECTURE.zh-CN.md)

# Platform Architecture — `llmops` (From Business to Cycles, Hardware & Differentiators)

> This document explains the architecture of the **LLMOps, Continuous Evaluation (Evals), Observability & Guardrails** platform for the fictional Super-App **XYZ** (Payments, Credit, Merchant Ops, and Semantic Analytics), detailing every operational cycle—including the closed-loop failure feedback cycle—alongside memory layout, security boundaries, and measurable engineering differentiators.

---

## Level 1 — Executive Overview: Domains & Local-First Scale

Running LLMs in financial and retail operations without governance causes silent prompt regressions (*schema drift* and policy hallucinations), LGPD/PII leaks, prompt injections, and runaway *frontier* token costs. The platform unifies **four XYZ domains** inside a `<= 5.5 GiB` Local-First footprint ([MACHINE.md](../.docs/MACHINE.md)):

1. **`refund_support` (`domain_code = 0`):** Consumer support, cancellations, and Pix MED disputes enforcing an autonomous refund ceiling of **`<= R$ 200.00`** (`REFUND_ALCADA_EXCEEDED`).
2. **`credit_assistant` (`domain_code = 1`):** Credit eligibility, limits, and invoice renegotiation blocking unauthorized approval or limit promises (`CREDIT_UNAUTHORIZED_PROMISE`).
3. **`merchant_ops` (`domain_code = 2`):** Operational copilot and settlement reconciliation for `600k` PJ merchants (`slm_local` default tier).
4. **`semantic_analytics` (`domain_code = 3`):** Read-only queries over certified metrics (`query_semantic_metric`, `list_certified_metrics`).

```mermaid
flowchart LR
    DATA[".data/\nParquet + ONNX"] --> PEFF
    subgraph PY["eval-obs-engine (Python DOP + DOD)"]
        direction TB
        PDOM["domain/\nResult + PII + Policy"] --> PTRANS["transformations/\nEval + A/B + Traces"] --> PEFF["effects/\nio.py + api.py + cli.py"]
        PDOM --> PENG["engine/\nONNX + SoA Cache L3"] --> PEFF
    end
    CONTRACTS["contracts/\n4 JSON Schemas"] <--> PEFF
    CONTRACTS <--> TEFF
    subgraph TS["llm-gateway (TypeScript TOP)"]
        direction TB
        TDOM["domain/\nFSM + FinOps + CB"] --> TGW["gateway/\nPrefilter + Router + Replay"] --> TEFF["effects/\ntrace-store + index.ts"]
    end
    TLA["models/\nTLA+ Proofs"] -.->|"Verifies"| TDOM
    INFRA["docker-compose.yml\nLangfuse + ClickHouse + Redis"] -.->|"Cloud / Staging"| PEFF
    INFRA -.-> TEFF
```

---

## Level 2 — Hybrid Service Split & Shared Contracts

Both runtimes share **4 strict JSON Schemas** (`additionalProperties: false`) under [contracts/](../contracts/): [gateway_request.schema.json](../contracts/gateway_request.schema.json), [guardrail_verdict.schema.json](../contracts/guardrail_verdict.schema.json), [trace_span.schema.json](../contracts/trace_span.schema.json), and [eval_gate_report.schema.json](../contracts/eval_gate_report.schema.json).

| Service | Language / Stack | Key Modules | Architectural Discipline |
| :--- | :--- | :--- | :--- |
| **`services/llm-gateway`** | **TypeScript** (`strict: true`, Bun, Zod, `@ts-model-checker/core`) | `domain/` (`prompt-lifecycle.ts`, `finops-budget.ts`, `circuit-breaker.ts`), `gateway/` (`guardrail-prefilter.ts`, `model-router.ts`, `resilience.ts`, `eval-gate-loader.ts`), `observability/` (`tracer.ts`, `failure-replay.ts`), `effects/` (`trace-store.ts`), `index.ts` | **TOP:** Branded types (`EvalGateEvidence`, `AuthorizedBudgetLease`) make bypassing Eval Gates or overdrawing token budgets unrepresentable at compile time. |
| **`services/eval-obs-engine`** | **Python 3.10** (`uv`, Polars, DuckDB, Numba, SciPy, scikit-learn, ONNX Runtime, FastAPI) | `domain/` (`pii_redactor.py`, `guardrail_policy.py`), `transformations/` (`silver_pipeline.py`, `eval_metrics.py`, `judge_calibration.py`, `ab_stats.py`, `trace_analytics.py`), `engine/` (`guardrails_onnx.py`, `semantic_cache_soa.py`), `effects/` (`io.py`, `api.py`, `eval_runner_io.py`, `redteam.py`, `cli.py`) | **DOP + DOD:** `import-linter` keeps `2/2` contracts forbidding `effects/` and `pandas` inside `domain/` and `transformations/`. |

---

## Level 3 — All 4 Operational Cycles (Runtime, Eval Gate, Resilience & Feedback Loop)

### Cycle 1 — Synchronous Request, Layered Guardrails, FinOps & SoA Cache (`< 20 ms p99` Budget)
Every request crosses a strict latency and security pipeline (`TS Gateway <= 6 ms` + `IPC <= 3 ms` + `Python Guardrails/Cache <= 11 ms`):

```mermaid
sequenceDiagram
    autonumber
    participant C as "Client / App"
    participant GW as "llm-gateway (TS)"
    participant PY as "eval-obs-engine (Py)"
    participant SC as "SemanticCacheSoA (L3)"
    participant PRV as "LLM / Fallback Chain"

    C->>GW: POST /v1/prefilter (messages without system role)
    GW->>GW: Fast Prefilter (NFKC + Cf + NFD + BRL) across ALL turns
    GW->>GW: ModelRouter + FinOps reserveTokens (atomic, NaN-safe)
    GW->>PY: POST /guardrails/check (X-Internal-Token)
    PY->>PY: ONNX injection_clf (Lock) + PII BR + Policy (approval=False)
    GW->>PY: POST /cache/lookup (domain, prompt_version, scope_hash, server now_ms)
    PY->>SC: Numba parallel cosine search (16,384 x 64 float32, RLock)
    alt Cache Hit (sim >= 0.88 & valid TTL)
        SC-->>GW: Cached response (zero external LLM cost)
    else Cache Miss
        GW->>PRV: CircuitBreaker + Retry/Jitter + Tier Provider
        PRV-->>GW: Structured Output (Zod validated)
        GW->>PY: POST /cache/insert (re-checks input & output guardrails)
    end
    GW->>GW: settleTokens (idempotent leaseId) + emit OTel TraceSpan
    GW-->>C: Response
```

### Cycle 2 — Governed Prompt Lifecycle & CI/CD Eval Gate (`PromptLifecycle` FSM)
No prompt change moves to production without passing calibration (`kappa >= 0.75`), deterministic metrics, and paired McNemar testing, sealed in TypeScript via a private `Symbol` (`PROMPT_GATE_BRAND` in [prompt-lifecycle.ts](../services/llm-gateway/src/domain/prompt-lifecycle.ts)):

```mermaid
stateDiagram-v2
    [*] --> Draft
    Draft --> Evaluated: EvalGateReport (Zod + domainId + kappa >= 0.75)
    Evaluated --> CanaryAB: trafficPercent in (0, 100)
    CanaryAB --> Production: No online McNemar regression
    Evaluated --> RolledBack: Threshold or McNemar fail
    CanaryAB --> RolledBack: Online regression detected
    Production --> RolledBack: Drift or incident
```

### Cycle 3 — Fault Resilience & Fallback Cycle (`CircuitBreakerFallback`)
External `429`/`503` outages never cascade across callers. Checked exhaustively via `@ts-model-checker/core` (`13` reachable states):

```mermaid
stateDiagram-v2
    [*] --> Closed
    Closed --> Open: Consecutive failures >= threshold
    Open --> HalfOpen: Cooldown elapsed (zero direct sends before)
    HalfOpen --> Closed: Probe succeeds
    HalfOpen --> Open: Probe fails (routes to Fallback Chain / Graceful Degrade)
```

### Cycle 4 — Closed-Loop Continuous Evaluation & Feedback Cycle *(Core Differentiator)*
Instead of treating evaluation as a one-time pre-deploy script, the platform binds **offline statistics**, **CI/CD blocking**, **production telemetry diagnostics**, and **deterministic failure replay** into a continuous self-hardening flywheel:

```mermaid
flowchart LR
    GS["1. Golden Sets\ncalibration\nholdout"] --> CAL["2. Judge Cal.\nKappa >= 0.75\nHuman Labels"]
    CAL --> DET["3. Evaluators\nMcNemar A/B\nJSON + Tools"]
    DET --> CI["4. CI Eval Gate\nexit 0 vs 2\nBlocks Drift"]
    CI --> FSM["5. TS FSM\nEvalGate Seal\nCanary -> Prod"]
    FSM --> DIAG["6. Diagnostics\nHotspots\nFailure Replay"]
    DIAG -->|"Replay -> Holdout"| GS
```

* **Steps 1–4 (`effects/eval_runner_io.py`, `judge_calibration.py`, `eval_metrics.py`, `ab_stats.py`):** Isolates `300 calibration` cases from `900 holdout` cases (`0%` train/test overlap), requires `Cohen's Kappa >= 0.75` against human ground truth before trusting automated verdicts, runs exact JSON/Tool-F1/BRL faithfulness checks, and enforces paired two-sided McNemar significance (`p < 0.05`) + quality floors (`schema >= 0.96`, `hallucination <= 0.02`, `redteam >= 0.95`), exiting with code `2` in [.github/workflows/eval-gate.yml](../.github/workflows/eval-gate.yml) if a candidate (`v2_regressed`) degrades.
* **Step 5 (`prompt-lifecycle.ts`, `eval-gate-loader.ts`):** Mints `EvalGateEvidence` only when `domainId` and `candidatePromptVersion` match; online regressions during `CanaryAB` trigger `rollbackPrompt`.
* **Step 6 (`trace_analytics.py` + `failure-replay.ts`):** `llmops-engine trace-diagnostics` uses Polars/DuckDB to isolate multi-turn failure hotspots (`refund_support` + `v2_regressed` at turns `2..5`), while `replayFailedSession()` replays the recorded JSONL trace offline using tool mocks and `exportFailureToGoldenCase()` turns real incidents directly into new `holdout` Golden Set tests—guaranteeing bugs never regress twice.

---

## Level 4 — Key Architectural Differentiators, Gains & Benefits

| Differentiator | Engineering Implementation | Proven Gain / Measurable Benefit |
| :--- | :--- | :--- |
| **1. Hybrid TOP + DOP + DOD** | Compile-time branded types & TLA+ in TS + pure Polars DOP (`import-linter`) + Numba/ONNX DOD in Python | Eliminates invalid lifecycle/budget transitions at compile time while keeping zero `pandas` and low RAM (`254.97 MB` peak benchmark RSS). |
| **2. Closed-Loop Eval & Replay Flywheel** | `Kappa` calibration + `McNemar` CI gate + `trace-diagnostics` + zero-network `FailureReplayEngine` | Detects `v2_regressed` automatically (`exit 2`), ranks multi-turn hotspots (`15.86%` hallucination / `18.74%` tool errors), and turns incidents into regression tests. |
| **3. CPU Sub-ms ONNX Guardrails + LGPD Precision** | `skl2onnx` (`66 KB`) with `threading.Lock` + `NFKC`/`Cf`/`NFD`/BRL-thousands + modulo-11/Luhn PII redactor | **`0.1653 ms p50` / `0.6516 ms p99`** (`30×` under `20 ms` budget) without GPUs, **`100%`** adversarial block & PII redaction, **`0%`** Order ID FPs. |
| **4. L3-Resident SoA Semantic Cache** | Contiguous `float32[16384, 64]` + `scope_hashes` (`blake2b`), `RLock`, prompt ID reclamation & Numba 12-thread SIMD | Fits inside `12 MiB` CPU L3 (**`4.2500 MiB`** hot footprint), **`4.68 ms p50`** lookup, zero cross-domain/cross-scope/expired leaks. |
| **5. Formal TLA+ & Agentic FinOps** | `@ts-model-checker/core` BFS verification + `slm_local` routing + atomic `NaN`-safe single-settle leases | Exhaustively **PASSED** (`CircuitBreakerFallback`, `FinOpsBudgetCache`, `PromptLifecycleEvalGate`) + **`63.32%` token cost reduction** (`$4.59 → $1.68 / 1k`). |
| **6. Multi-Round Adversarial Hardening** | 4 full-mode `/security-audit` passes (`run-1` → `run-4`, PRs #8 & #9) | Remediated `29` findings (`O_NOFOLLOW`, fail-closed auth, Slowloris timeouts, multi-turn prefilter, `@sha256` digests, `LLMOPS_REQUIRE_ONNX=1`) to **`0` confirmed vulns**. |

---

## Level 5 — Security Confinement & Supply Chain
* **Filesystem Confinement (`effects/io.py`):** `read_text_safe`, `write_text_safe`, `write_bytes_safe`, `scan_parquet`, and `run_redteam_suite` enforce `O_NOFOLLOW`, `base_dir` validation, symlink rejection, atomic `os.replace`, and DuckDB `enable_external_access=false`.
* **Container & CI Supply Chain:** Non-root Dockerfiles (`appuser` / `bun`), immutable `@sha256` image digests across [docker-compose.yml](../docker-compose.yml), read-only `:ro` ONNX mount with `LLMOPS_REQUIRE_ONNX=1`, ClickHouse/Redis/Postgres credentials, and least-privilege CI (`contents: read` + 40-char SHA-pinned Actions).
