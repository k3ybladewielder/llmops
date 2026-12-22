> **Language / Idioma / 语言:** [English](SOLUTION.md) | **Português (PT-BR)** | [简体中文 (ZH-CN)](SOLUTION.zh-CN.md)

# Arquitetura da Solução (`SOLUTION.md`) — `ds/cases/llmops`

> **Case 02:** LLMOps, Avaliação Contínua (Evals), Observabilidade & Guardrails para o Super-App de Marketplace & Fintech fictício **XYZ** (`refund_support`, `credit_assistant`, `merchant_ops`, `semantic_analytics`).

---

## 1. Visão Geral Híbrida (TypeScript TOP + Python DOP/DOD)

A plataforma divide responsabilidades segundo o ponto forte de cada runtime, conectados por **contratos JSON Schema compartilhados** em `contracts/` (`additionalProperties: false`):

| Camada | Serviço & Stack | Paradigmas & Garantias |
| :--- | :--- | :--- |
| **Runtime Gateway, FinOps, Resiliência & Tracing** | `services/llm-gateway/` (`TypeScript strict: true`, `Bun`, `Zod`, `@ts-model-checker/core`) | **TOP:** *Branded Types*, *Discriminated Unions*, `Result<T, E>`, provas BFS/Tarjan de `CircuitBreaker`, `TokenBudget` e `PromptLifecycle` |
| **Evals Contínuos, Observabilidade & Núcleo Numérico** | `services/eval-obs-engine/` (`Python 3.10`, `uv`, `Polars`, `DuckDB`, `SciPy`, `ONNX Runtime`, `Numba`) | **DOP:** `domain/` e `transformations/` puros (`import-linter`, zero `pandas`) · **DOD:** Cache Semântico **SoA** em L3 (`12 MiB`) e Guardrails ONNX `< 20 ms p99` |

---

## 2. Mapeamento dos 5 Subproblemas para a Solução

1. **Regressões Silenciosas & Falta de Eval-Driven Development:**
   - Golden Sets versionados (`1.200` casos em `calibration`/`holdout`) + avaliadores determinísticos (`eval_metrics.py`) + calibração de juiz contra rótulos humanos via **Cohen's Kappa** (`judge_calibration.py`) + testes A/B pareados (**McNemar** e **Bootstrap**, `ab_stats.py`) + CLI `eval-gate` bloqueante no CI (`.github/workflows/eval-gate.yml`) acoplado à FSM `PromptLifecycle` (`eval-gate-loader.ts`).
2. **Alucinações, *Prompt Injection* & Vazamento de PII (LGPD):**
   - Normalização Unicode **NFKC** + remoção de categoria `Cf` + dobramento de diacríticos `NFD` + redator matemático de PII brasileiro (`CPF` módulo 11, `CNPJ` incl. `XX.XXX.XXX/XXXX-XX`, `PAN` Luhn, `Pix` UUID, e-mail, telefone BR com zero falsos positivos em IDs numéricos) + classificador leve em **ONNX Runtime** (`injection_clf.onnx`, `66 KB`, `zipmap=False`) + *policy check* de alçada (`refund_support <= R$ 200`, `credit_assistant`) + Red-Teaming runner (`600` casos holdout).
3. **Falhas Imprevisíveis Multi-Turn & *Tool Calling*:**
   - `buildValidatedSpan()` compatível OTel/Langfuse (`parent_span_id`, `tool_calls[]`, `TTFT`/`TPOT`) + `LocalTraceStore` + **`FailureReplayEngine`** (`failure-replay.ts`) re-executando sessões falhas deterministicamente com mocks gravados e exportando casos de regressão para o Golden Set, somado a `trace_analytics.py` + `trace-diagnostics` em Polars/DuckDB.
4. **Explosão de Custos & Latência (*Agentic FinOps*):**
   - `ModelRouter` com *Model Tiering* (`slm_local`, `mid_tier`, `frontier`) + `FinOpsBudgetManager` com reserva/liquidação atômica (`remainingTokens >= 0`, proteção `NaN`, idempotente por `leaseId`) + **`SemanticCacheSoA`** (`float32[16384, 64]` = `4,25 MiB` em cache L3, isolamento por `(domain_id, prompt_version, scope_key)` + TTL, busca cosseno paralela via Numba).
5. **Resiliência & *Hardening* em Produção:**
   - `ResilienceOrchestrator` com **Circuit Breaker** (`Closed → Open → HalfOpen`), **Fallback Chain** multi-provedor, degradação graciosa e validação `Zod` de *Structured Outputs*, verificados exaustivamente via **`@ts-model-checker/core`**.

---

## 3. Teoremas Invariantes Verificados (TOP)

* **T1 (Pureza DOP):** `import-linter` mantém `2/2` contratos proibindo `effects` e `pandas` em `domain/` e `transformations/`.
* **T2 (Eval Gate):** `PromptLifecycleEvalGate` (**PASSED**, 6 estados) + `evaluatePrompt()` impedem promoção a `Production` sem `EvalGateReport` aprovado e compatível com `domainId`.
* **T3 (Segurança & Alçada):** `GuardrailsOnnxEngine` + `pii_redactor.py` provam `100%` de redação PII válida e `0%` de falso positivo em IDs de pedido (via `Hypothesis`).
* **T4 (FinOps & Isolamento):** `FinOpsBudgetCache` (**PASSED**, 16 estados) + `fast-check` provam `remainingTokens ∈ [0, dailyLimitTokens]` e zero *cache hit* cross-domain/cross-prompt/cross-scope/expirado.
* **T5 (Resiliência):** `CircuitBreakerFallback` (**PASSED**, 13 estados) + `fast-check` provam zero envio direto em `OPEN` antes do cooldown e término garantido sem deadlock.

---

## 4. Evolução Local-First → Cloud (`docker-compose.yml`)

A POC roda **100% Local-First** dentro de `~5–7 GiB` livres de RAM (Polars/DuckDB/Parquet `zstd`, JSONL, SoA em memória, ONNX CPU). Para Cloud/Staging, o [docker-compose.yml](../docker-compose.yml) sobe `Langfuse + ClickHouse + PostgreSQL + Redis + Prometheus + Grafana` + os dois serviços containerizados pinados por `@sha256` (com `litellm-proxy` opcional via perfil `optional-litellm`).
