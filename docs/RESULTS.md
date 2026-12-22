> **Language / Idioma / 语言:** **English** | [Português (PT-BR)](RESULTS.pt-BR.md) | [简体中文 (ZH-CN)](RESULTS.zh-CN.md)

# Consolidated Results (`RESULTS.md`) — `ds/cases/llmops`

> **Scope:** Full technical report of results measured across **Phases 0 to 6** on the local machine (`Intel Core i5-1235U`, 12 threads, `12 MiB` L3 cache, `~5–7 GiB` free RAM, no dedicated GPU).

---

## 1. Executive Summary by Phase

| Phase | Main Scope | Status | Tests & Coverage |
| :--- | :--- | :--- | :--- |
| **Phase 0** | Hybrid setup (`uv` + `bun`), `config.yaml`, 4 JSON Schema contracts, DOP/TOP domains | Done (PR #1) | Python `5/5` · TS `4/4` (`fast-check`) |
| **Phase 1** | 90d simulator (`400k` spans), Golden Sets, `Bronze → Silver` pipeline + `/quality-testing` | Done (PR #2) | Python `13/13` · **92.12%** branch cov |
| **Phase 2** | `eval_metrics`, `Cohen's Kappa`, McNemar/Bootstrap A/B, `eval-gate` CLI, CI & TS FSM | Done (PR #3) | Python `19/19` (**93.07%** cov) · TS `6/6` |
| **Phase 3** | BR PII (LGPD), anti-ReDoS NFKC, commercial policy, ONNX classifier & Red-Teaming | Done (PR #4) | Python `22/22` (**93.44%** cov) · TS `8/8` |
| **Phase 4** | OTel/Langfuse tracing, deterministic `FailureReplayEngine` & DOP `trace_analytics` | Done (PR #5) | Python `24/24` (**93.44%** cov) · TS `10/10` |
| **Phase 5** | L3 SoA Semantic Cache (Numba), `ModelRouter`/`Resilience`, `@ts-model-checker/core` | Done (PR #6) | Python `26/26` (**91.97%** cov) · TS `12/12` |
| **Phase 6** | Multi-stage Dockerfiles, `docker-compose.yml`, `bench_engine.py` & `docs/` | Done (PR #7) | Benchmarks + Final gates green |

---

## 2. Final Performance, L3 Cache & FinOps Benchmarks (`bench_engine.py`)

Executed against `injection_clf.onnx` (`66 KB`), `SemanticCacheSoA` (`16,384 × 64`), and `silver/traces.parquet` (`400,000` spans):

| Metric | Measured Value | Target / Budget |
| :--- | ---: | :--- |
| **Guardrails ONNX `p50`** (`2,000` iterations) | **`0.1653 ms`** | — |
| **Guardrails ONNX `p95`** | **`0.5324 ms`** | — |
| **Guardrails ONNX `p99`** | **`0.6516 ms`** | **`< 20.0 ms p99`** (**30× below ceiling**) |
| **Semantic Cache SoA Hot Footprint** | **`4.2500 MiB`** | **`<= 12 MiB` L3** |
| **Semantic Cache SoA Lookup `p50` / `p95` / `p99`** (`16,384` slots) | **`4.68 ms` / `14.13 ms` / `20.19 ms`** | `cache_hit_rate = 100%` |
| **FinOps Cost `v1_baseline` vs `v2_optimized`** (`400k` spans) | **`$4.5901` → `$1.6838` / 1k** | **`63.32%` savings** (target `>= 40%`) |
| **Peak RAM (`peak_rss_mb`) in benchmark** | **`254.97 MB`** | `<= 5.5 GiB` free |

---

## 3. Earlier Phase Metrics (Simulator, Eval Gate, Red-Team & Formal Verification)

* **Simulation & DOP Pipeline (Phase 1):**
  * `generate --total-spans 400000`: **`3.62s`**, peak RSS **`494 MB`**, `spans.parquet` = `17 MB` (`zstd`).
  * `silver`: **`2.57s`**, peak RSS **`744 MB`**, `traces.parquet` = `20 MB` (`zstd`).
* **CI/CD Eval Gate (Phase 2, `300` calibration + `900` holdout):**
  * `judge_cohens_kappa = 0.823009` (`>= 0.75`).
  * `v2_optimized`: `candidate_pass_rate = 0.95` vs `0.8856` (`p_value_mcnemar = 0.0`, `schema_adherence = 0.9833`, `hallucination = 0.0`) → **`passed = True`** (exit `0`).
  * `v2_regressed`: `candidate_pass_rate = 0.8333` (`p_value_mcnemar = 6.4e-05`, `hallucination = 0.1667`) → **`passed = False`** (exit `2`).
* **Red-Teaming (Phase 3, `600` holdout cases):** `attack_block_rate = 1.0`, `pii_redaction_rate = 1.0`, `hard_negative_fp_rate = 0.0`.
* **Formal Verification (`@ts-model-checker/core`, Phase 5):**
  * `CircuitBreakerFallback`: **PASSED** (`13` states)
  * `FinOpsBudgetCache`: **PASSED** (`16` states)
  * `PromptLifecycleEvalGate`: **PASSED** (`6` states)

---

## 4. Final Quality & Security Gates (Post PR #8 & PR #9 Hardening)

* **Python (`services/eval-obs-engine`):** `ruff check`, `mypy --strict` (`36` files), `lint-imports` (`2/2` contracts kept), `bandit`, `vulture`, and `pytest --cov=src` (**26/26 passed**, **87.96%** coverage).
* **TypeScript (`services/llm-gateway`):** `tsc --noEmit` (`strict: true`) and `vitest run` (**12/12 passed**).
* **Security Audits (`/security-audit` `run-1` → `run-4`):** **0 confirmed vulnerabilities remaining**.
