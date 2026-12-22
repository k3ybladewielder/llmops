> **Language / Idioma / 语言:** **English** | [Português (PT-BR)](README.pt-BR.md) | [简体中文 (ZH-CN)](README.zh-CN.md)

# XYZ LLMOps — Continuous Evaluation (Evals), Observability & Guardrails

Enterprise platform for **LLMOps, Continuous Evals, Multi-Turn Observability, Sub-20 ms Guardrails, Agentic FinOps, and Production Resilience** built for the fictional Super-App **XYZ** (Brazilian Marketplace & Digital Account / Fintech), implemented in a hybrid **TypeScript (`strict: true`, TOP + `@ts-model-checker/core`)** and **Python (`Polars` DOP + `ONNX Runtime`/`Numba` DOD)** architecture, **Local-First** and ready to scale to **AWS, GCP, and Azure**.

---

## 1. The Business Problem

Based on an empirical analysis of **856 engineering job descriptions** across **464 companies**, **LLMOps, Evals, Observability & Guardrails** tied for the #1 overall demand (**157 roles / 18.3%** across **115 companies**). Materialized at **XYZ** (**200M LLM interactions/month**, **65M users**, **600k PJ merchants**, **2,000 Brazilian cities**), running generative AI without governance exposed **five critical failures**:

1. **Silent Prompt Regressions & Lack of Eval-Driven Development:** Prompt edits and model swaps shipped without versioned *golden sets*, human-calibrated *LLM-as-a-Judge* (**Cohen's Kappa**), paired statistical A/B tests, or blocking CI/CD eval gates.
2. **Hallucinations, Prompt Injection & PII Leaks (LGPD):** Agents connected to transactional APIs faced Unicode/NFKC-obfuscated prompt injections, unauthorized commercial promises (refunds `> R$ 200.00` or guaranteed credit approvals), and raw Brazilian PII (`CPF`, `CNPJ`, `Pix`, `PAN`, email, phone) leaking externally.
3. **Unreproducible Multi-Turn & Tool-Calling Bugs:** Multi-turn tool chains failed intermittently without end-to-end tracing (`TTFT`/`TPOT`, `tool_calls[]`) or deterministic offline replay.
4. **FinOps Cost & Latency Explosion:** Sending repetitive merchant queries to *frontier* models destroyed unit economics without model tiering, atomic token budgets, or semantic caching.
5. **Lack of Resilience & Edge Hardening:** Upstream `429`/`503` outages lacked circuit breakers, fallback chains, strict schemas, and defense against concurrency/path/injection bypasses.

---

## 2. Solution Overview

The platform splits responsibilities across two strictly contracted services (`contracts/*.schema.json`) covering XYZ's 4 product domains (`refund_support`, `credit_assistant`, `merchant_ops`, `semantic_analytics`):

* **LLM Gateway (`services/llm-gateway/` — TypeScript `strict: true`, TOP):** Enforces compile-time `PromptLifecycle` FSM (`EvalGateEvidence`), atomic `FinOpsBudgetManager` leases (`NaN`-safe, single-settle), `CircuitBreakerFallback`, `NFKC` + `\p{Cf}` + `NFD` prefiltering (`guardrail-prefilter.ts`), `ModelRouter` tiering (`slm_local` / `mid_tier` / `frontier`), OTel/JSONL tracing (`LocalTraceStore`), offline **`FailureReplayEngine`**, and exhaustive TLA+ proofs via `@ts-model-checker/core`.
* **Eval & Observability Engine (`services/eval-obs-engine/` — Python 3.10, DOP + DOD):** Generates faithful **400,000-span / 90-day** telemetry and zero-overlap Golden Sets in Parquet (`zstd`) + Polars + DuckDB (`O_NOFOLLOW` confinement); runs `Cohen's Kappa` + paired `McNemar` `eval-gate` CI checks; serves thread-safe **ONNX Runtime** guardrails (`66 KB`, `0.6516 ms p99`) + Brazilian PII redaction (`0%` Order ID false positives); and accelerates semantic caching via an **L3-resident Numba SoA buffer** (`4.25 MiB`, isolated by `domain_id`, `prompt_version`, `scope_key`, and TTL).

---

## 3. Detailed Documentation by Topic

### 3.1 Architecture Blueprint (Business to L3 Cache)
Four-level breakdown of XYZ's 4 domains, hybrid TypeScript/Python boundary, 4 JSON Schema contracts, `PromptLifecycle` state machine, layered guardrails, and security controls.  

```mermaid
flowchart LR
    CLIENT["Client / App"] -->|"GatewayRequest"| GW["services/llm-gateway\n(TS strict · TOP + TLA+)"]
    GW -->|"Fast Prefilter + FinOps\n+ CircuitBreaker + Replay"| CONTRACTS["contracts/*.schema.json\n(4 Strict JSON Schemas)"]
    CONTRACTS <-->|"FastAPI + X-Internal-Token"| PY["services/eval-obs-engine\n(Python 3.10 · DOP + DOD)"]
    PY -->|"Guardrails ONNX\n(0.65 ms p99)"| CACHE["SemanticCacheSoA\n(4.25 MiB L3 · Numba)"]
    PY <-->|"Polars / DuckDB\n(O_NOFOLLOW)"| DATA[".data/\nParquet ZSTD, Golden Sets & ONNX"]
    GW -.->|"Cloud / Staging"| CLOUD["docker-compose.yml\nLangfuse, ClickHouse, Postgres, Redis, Grafana"]
```

**Read details:** **[ARCHITECTURE.md](ARCHITECTURE.md)**

### 3.2 Solution Design, Theorems & Trade-Offs
Maps each of the 5 market pain points to architectural decisions, summarizes the 5 verified TOP invariant theorems (`T1–T5`), and documents why the POC runs zero-`pandas` Local-First while keeping [docker-compose.yml](../docker-compose.yml) ready for staging/cloud.  
**Read details:** **[SOLUTION.md](SOLUTION.md)**

### 3.3 Consolidated Results & Benchmarks
Full metrics across Phases 0–6 (`Kappa = 0.823009`, `v2_optimized 95.0%` vs `v2_regressed 83.33%`, Red-Team `100%` block, ONNX `0.6516 ms p99`, SoA cache `4.25 MiB`, FinOps `-63.32%` cost cut, `254.97 MB` peak RSS) and TLA+ model checking results.  
**Read details:** **[RESULTS.md](RESULTS.md)**

### 3.4 Step-by-Step Testing Guide
Hands-on instructions to generate the 90-day synthetic dataset, train the ONNX classifier, run `redteam`, `eval-gate`, and `trace-diagnostics`, execute Python and TypeScript static/unit/property suites, and run `bench_engine.py`.  
**Read details:** **[HOW-TO-TEST.md](HOW-TO-TEST.md)**

### 3.5 Quality Catalog, Metrics & Security Audits
Inventory of all `26` Python tests (`87.96%` coverage) and `12` TypeScript tests, static gates (`ruff C901<=10`, `mypy --strict`, `import-linter`, `bandit`, `vulture`), TLA+ proofs, benchmark interpretation, and `/security-audit` `run-1` → `run-4` outcomes (`0` confirmed vulnerabilities).  
**Read details:** **[QUALITY-TESTS.md](QUALITY-TESTS.md)**

### 3.6 How to Scale to the Cloud (AWS, GCP & Azure)
Concrete Local-First POC → Cloud migration guide swapping only `effects/` adapters (`S3`/`GCS`/`ADLS`, managed `Redis`, `Langfuse` on `Postgres` + `ClickHouse`, `Prometheus`/`Grafana`, optional `litellm-proxy`, `@sha256`-pinned CPU containers, and fail-closed `LLMOPS_REQUIRE_ONNX=1`), plus CI/CD automation in [.github/workflows/eval-gate.yml](../.github/workflows/eval-gate.yml).  
**Read details:** **[HOW-SCALE-TO-CLOUD.md](HOW-SCALE-TO-CLOUD.md)**

---

## 4. Quickstart Local-First (No GPU / No Paid APIs)

### 1. Python (`services/eval-obs-engine/`)
```bash
cd services/eval-obs-engine
uv sync --all-groups

# Generate 400k spans (90 days), Golden Sets, and adversarial corpus
uv run llmops-engine generate --total-spans 400000
uv run llmops-engine silver

# Train ONNX prompt-injection classifier and run Red-Teaming (600 cases)
uv run llmops-engine train-guardrail
uv run llmops-engine redteam

# Run CI/CD Eval Gate (v2_optimized passes; v2_regressed is blocked with exit 2)
uv run llmops-engine eval-gate --baseline v1_baseline --candidate v2_optimized
uv run llmops-engine trace-diagnostics --min-spans 200

# Benchmarks (ONNX Guardrails, L3 SoA Semantic Cache, FinOps) & Quality Gates
uv run python tests/bench_engine.py
uv run ruff check src tests && uv run mypy --strict src tests && uv run lint-imports && uv run pytest --cov=src
```

### 2. TypeScript (`services/llm-gateway/`)
```bash
cd services/llm-gateway
bun install
bun run typecheck
bun run test
```

### 3. Cloud / Staging Stack (`docker-compose.yml`)
```bash
docker compose up -d
# Optional (Decision D3): LiteLLM Proxy as upstream aggregator
docker compose --profile optional-litellm up -d
```
