> **Language / Idioma / 语言:** **English** | [Português (PT-BR)](ARCHITECTURE.pt-BR.md) | [简体中文 (ZH-CN)](ARCHITECTURE.zh-CN.md)

# Platform Architecture — `llmops` (From Business to Hardware)

> This document explains the architecture of the **LLMOps, Continuous Evaluation (Evals), Observability & Guardrails** platform for the fictional Super-App **XYZ** (Payments, Credit, Merchant Ops, and Semantic Analytics), moving from business domains down to memory layouts, contracts, and security boundaries.

---

## Level 1 — Executive Overview: What Is the Platform and Who Uses It?

Running LLMs in financial and retail operations without governance causes three failures: silent prompt regressions (*schema drift* or policy hallucinations), LGPD/PII leaks and prompt injections, and runaway token costs on *frontier* models.

The `llmops` platform centralizes **four business domains** on a single **Local-First** architecture (`<= 5.5 GiB` RAM budget in `.docs/MACHINE.md`):

1. **`refund_support` (`domain_code = 0`):** Consumer support, cancellations, refunds, and MED disputes, enforcing an autonomous refund limit of **`<= R$ 200.00`** (`REFUND_ALCADA_EXCEEDED`).
2. **`credit_assistant` (`domain_code = 1`):** Credit eligibility, limits, and renegotiation, blocking unauthorized credit approvals or limit promises (`CREDIT_UNAUTHORIZED_PROMISE`).
3. **`merchant_ops` (`domain_code = 2`):** Operational copilot and settlement reconciliation for PJ merchants (`slm_local` default tier).
4. **`semantic_analytics` (`domain_code = 3`):** Read-only queries over certified business metrics (`query_semantic_metric`, `list_certified_metrics`).

```mermaid
flowchart LR
    DATA[".data/\nParquet + ONNX"] --> PY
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

## Level 2 — Hybrid Service Split (`llm-gateway` in TypeScript + `eval-obs-engine` in Python)

Both services communicate through 4 strict JSON Schemas (`additionalProperties: false`) under [contracts/](../contracts/):
* [gateway_request.schema.json](../contracts/gateway_request.schema.json)
* [guardrail_verdict.schema.json](../contracts/guardrail_verdict.schema.json)
* [trace_span.schema.json](../contracts/trace_span.schema.json)
* [eval_gate_report.schema.json](../contracts/eval_gate_report.schema.json)

| Service | Language / Stack | Core Responsibility | Architectural Discipline |
| :--- | :--- | :--- | :--- |
| **`services/llm-gateway`** | **TypeScript** (`strict: true`, Bun, Zod, `@ts-model-checker/core`) | HTTP entrypoint (`src/index.ts`), fast prefilter (`guardrail-prefilter.ts`), `PromptLifecycle` FSM, `FinOpsBudgetManager`, `CircuitBreaker`, `ModelRouter`, OTel tracing & replay (`trace-store.ts`, `failure-replay.ts`). | **Theorem-Oriented Programming (TOP):** branded types (`EvalGateEvidence`, `AuthorizedBudgetLease`) make bypassing Eval Gates or overdrawing FinOps budgets unrepresentable at compile time. |
| **`services/eval-obs-engine`** | **Python 3.10** (`uv`, Polars, DuckDB, Numba, SciPy, scikit-learn, ONNX Runtime, FastAPI) | 90-day synthetic telemetry simulator (`400k` spans), `Bronze → Silver` ZSTD Parquet pipeline, `Cohen's Kappa` + `McNemar` A/B Eval Gate, ONNX Guardrails + PII redactor, `SemanticCacheSoA`, and multi-turn `trace_analytics`. | **Data-Oriented Programming (DOP) & DOD:** `import-linter` enforces that `domain/` and `transformations/` never import `effects/` or `pandas`. |

---

## Level 3 — Core Flows (State, Guardrails, Cache & Replay)

### 3.1 CI/CD Prompt Lifecycle (`PromptLifecycle` FSM)
No prompt reaches production without passing statistical and guardrail gates in `eval-gate` and validating `domain_id` + `candidate_prompt_version` against [prompt-lifecycle.ts](../services/llm-gateway/src/domain/prompt-lifecycle.ts):

```mermaid
stateDiagram-v2
    [*] --> Draft
    Draft --> Evaluated: EvalGateReport (kappa >= 0.75, schema >= 0.96, hallucination <= 0.02, redteam >= 0.95)
    Evaluated --> CanaryAB: trafficPercent in [1..50]
    CanaryAB --> Production: No online McNemar regression
    Evaluated --> RolledBack: Regression
    CanaryAB --> RolledBack: Online regression detected
    Production --> RolledBack: Drift / incident
```

### 3.2 Layered Guardrails & `<= 20 ms p99` Platform Overhead Budget
1. **TypeScript Prefilter (`guardrail-prefilter.ts`):** Caps input at `16,384` chars, applies Unicode `NFKC` + strips format chars (`\p{Cf}`), folds diacritics (`NFD` strip `\p{Mn}`), checks injection substrings and PT-BR/EN commercial policies (including BRL thousands separators like `R$ 1.500,00`), and inspects **all** messages in multi-turn requests.
2. **Python ONNX + PII Worker (`effects/api.py`, `engine/guardrails_onnx.py`):** Authenticates callers via `X-Internal-Token` (`hmac.compare_digest`, fail-closed `503` if unconfigured unless `LLMOPS_ALLOW_UNAUTHENTICATED_LOCAL=1`), serializes ONNX inference (`injection_clf.onnx`, `66 KB`, `threading.Lock`), redacts validated CPF, CNPJ (including `XX.XXX.XXX/XXXX-XX`), Luhn PAN, Pix UUID, Email, and BR Phone while preserving hard-negative 11-digit Order IDs, and forces `has_verified_tool_approval=False` server-side.
3. **L3-Resident Semantic Cache (`engine/semantic_cache_soa.py`):** Stores `16,384 × 64` `float32` normalized embeddings + `domain_codes`, `prompt_ids`, `scope_hashes` (`blake2b`), `expires_at_ms` (server clock), `hit_counts`, and `occupied` flags in contiguous NumPy arrays (**`4.25 MiB`** hot footprint inside the `12 MiB` L3 cache), protected by `threading.RLock` and strictly isolated by `(domain_id, prompt_version, scope_key, TTL)`.

### 3.3 Multi-Turn Trace Diagnostics & Deterministic Failure Replay
* **Python (`transformations/trace_analytics.py`):** Groups `silver/traces.parquet` by `(domain_id, prompt_version, turn_idx)` to rank failure hotspots (identifying `refund_support` + `v2_regressed` at turns `2..5`).
* **TypeScript (`effects/trace-store.ts`, `observability/failure-replay.ts`):** Validates `RecordedSession` lines with Zod (`RecordedSessionSchema.safeParse`), replays multi-turn failures offline using recorded tool mocks, and exports regressions directly into `holdout` Golden Set cases.

---

## Level 4 — Security Hardening Summary
* **Path & Symlink Confinement (`effects/io.py`):** `read_text_safe`, `write_text_safe`, `write_bytes_safe`, and `scan_parquet` enforce `O_NOFOLLOW`, `base_dir` confinement, atomic `os.replace`, and DuckDB `enable_external_access=false`.
* **Container & CI Supply Chain:** All Dockerfiles run as non-root (`appuser` / `bun`), all base and Compose images are pinned with immutable `@sha256` digests, `eval-obs-engine` runs fail-closed with `LLMOPS_REQUIRE_ONNX=1`, ClickHouse/Redis/Postgres require credentials, and `.github/workflows/eval-gate.yml` uses `contents: read` with 40-char SHA-pinned Actions.
