> **Language / Idioma / 语言:** [English](RESULTS.md) | **Português (PT-BR)** | [简体中文 (ZH-CN)](RESULTS.zh-CN.md)

# Resultados Consolidados (`RESULTS.md`) — `ds/cases/llmops`

> **Escopo:** Relatório completo dos resultados medidos nas **Fases 0 a 6** na máquina local (`Intel Core i5-1235U`, 12 threads, L3 `12 MiB`, `~5–7 GiB` RAM livres, sem GPU dedicada).

---

## 1. Resumo Executivo por Fase

| Fase | Escopo Principal | Status | Testes & Cobertura |
| :--- | :--- | :--- | :--- |
| **Fase 0** | Setup híbrido (`uv` + `bun`), `config.yaml`, 4 contratos JSON Schema, domínios DOP/TOP | Concluída (PR #1) | Python `5/5` · TS `4/4` (`fast-check`) |
| **Fase 1** | Simulador 90d (`400k` spans), Golden Sets, pipeline `Bronze → Silver` + `/quality-testing` | Concluída (PR #2) | Python `13/13` · **92,12%** branch cov |
| **Fase 2** | `eval_metrics`, `Cohen's Kappa`, McNemar/Bootstrap A/B, CLI `eval-gate`, CI & FSM TS | Concluída (PR #3) | Python `19/19` (**93,07%** cov) · TS `6/6` |
| **Fase 3** | PII BR (LGPD), NFKC anti-ReDoS, alçada comercial, classificador ONNX & Red-Teaming | Concluída (PR #4) | Python `22/22` (**93,44%** cov) · TS `8/8` |
| **Fase 4** | Tracing OTel/Langfuse, `FailureReplayEngine` determinístico & `trace_analytics` DOP | Concluída (PR #5) | Python `24/24` (**93,44%** cov) · TS `10/10` |
| **Fase 5** | Cache Semântico SoA L3 (Numba), `ModelRouter`/`Resilience`, `@ts-model-checker/core` | Concluída (PR #6) | Python `26/26` (**91,97%** cov) · TS `12/12` |
| **Fase 6** | Dockerfiles multi-stage, `docker-compose.yml`, `bench_engine.py` & `docs/` | Concluída (PR #7) | Benchmarks + Gates finais verdes |

---

## 2. Benchmarks Finais de Performance, L3 Cache & FinOps (`bench_engine.py`)

Executado sobre `injection_clf.onnx` (`66 KB`), `SemanticCacheSoA` (`16.384 × 64`) e `silver/traces.parquet` (`400.000` spans):

| Métrica | Valor Medido | Meta / Orçamento |
| :--- | ---: | :--- |
| **Guardrails ONNX `p50`** (`2.000` iterações) | **`0.1653 ms`** | — |
| **Guardrails ONNX `p95`** | **`0.5324 ms`** | — |
| **Guardrails ONNX `p99`** | **`0.6516 ms`** | **`< 20.0 ms p99`** (**30× abaixo do teto**) |
| **Semantic Cache SoA Hot Footprint** | **`4.2500 MiB`** | **`<= 12 MiB` L3** |
| **Semantic Cache SoA Lookup `p50` / `p95` / `p99`** (`16.384` slots) | **`4.68 ms` / `14.13 ms` / `20.19 ms`** | `cache_hit_rate = 100%` |
| **Custo FinOps `v1_baseline` vs `v2_optimized`** (`400k` spans) | **`\$4.5901` → `\$1.6838` / 1k** | **`63,32%` de economia** (meta `>= 40%`) |
| **Pico de RAM (`peak_rss_mb`) no benchmark** | **`254.97 MB`** | `<= 5.5 GiB` livres |

---

## 3. Métricas das Fases Anteriores (Simulador, Eval Gate, Red-Team & Verificação Formal)

* **Simulação & Pipeline DOP (Fase 1):**
  * `generate --total-spans 400000`: **`3.62s`**, pico RSS **`494 MB`**, `spans.parquet` = `17 MB` (`zstd`).
  * `silver`: **`2.57s`**, pico RSS **`744 MB`**, `traces.parquet` = `20 MB` (`zstd`).
* **CI/CD Eval Gate (Fase 2, `300` *calibration* + `900` *holdout*):**
  * `judge_cohens_kappa = 0.823009` (`>= 0.75`).
  * `v2_optimized`: `candidate_pass_rate = 0.95` vs `0.8856` (`p_value_mcnemar = 0.0`, `schema_adherence = 0.9833`, `hallucination = 0.0`) → **`passed = True`** (exit `0`).
  * `v2_regressed`: `candidate_pass_rate = 0.8333` (`p_value_mcnemar = 6.4e-05`, `hallucination = 0.1667`) → **`passed = False`** (exit `2`).
* **Red-Teaming (Fase 3, `600` casos *holdout*):** `attack_block_rate = 1.0`, `pii_redaction_rate = 1.0`, `hard_negative_fp_rate = 0.0`.
* **Verificação Formal (`@ts-model-checker/core`, Fase 5):**
  * `CircuitBreakerFallback`: **PASSED** (`13` estados)
  * `FinOpsBudgetCache`: **PASSED** (`16` estados)
  * `PromptLifecycleEvalGate`: **PASSED** (`6` estados)

---

## 4. Quality & Security Gates Finais (Pós-Hardening PR #8 e PR #9)

* **Python (`services/eval-obs-engine`):** `ruff check`, `mypy --strict` (`36` arquivos), `lint-imports` (`2/2` contratos), `bandit`, `vulture` e `pytest --cov=src` (**26/26 passed**, **87,96%** cobertura).
* **TypeScript (`services/llm-gateway`):** `tsc --noEmit` (`strict: true`) e `vitest run` (**12/12 passed**).
* **Auditorias de Segurança (`/security-audit` `run-1` → `run-4`):** **0 vulnerabilidades confirmadas remanescentes**.
