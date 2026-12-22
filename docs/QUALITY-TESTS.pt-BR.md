> **Language / Idioma / 语言:** [English](QUALITY-TESTS.md) | **Português (PT-BR)** | [简体中文 (ZH-CN)](QUALITY-TESTS.zh-CN.md)

# Catálogo de Testes, Métricas de Qualidade & Interpretação — `llmops`

> **Última execução verificada:** `2026-12-22` · **Ambiente:** POC Local-First ([MACHINE.md](../.docs/MACHINE.md)) · **Comandos de execução:** [HOW-TO-TEST.pt-BR.md](./HOW-TO-TEST.pt-BR.md).

Este documento cataloga todos os testes em Python e TypeScript, verificações formais, auditorias de segurança e benchmarks em `cases/llmops`, explicando o que cada métrica mede e o que os resultados observados comprovam.

---

## 1. Resumo dos Últimos Gates Verificados (`2026-12-22`)

| Categoria | Serviço | Ferramenta / Comando | Resultado Verificado | Meta / Gate |
| :--- | :--- | :--- | :--- | :---: |
| **Lint & Complexidade (`C901`)** | Python | `ruff check src tests` | **All checks passed** (`CC <= 10`) | 0 erros |
| **Tipagem Estrita** | Python | `mypy --strict src tests` | **0 issues** em `36` arquivos | 0 erros |
| **Pureza Arquitetural (DOP)** | Python | `lint-imports` | **2 contracts kept, 0 broken** (`58` arquivos, `145` deps) | 0 violações |
| **SAST (Segurança Estática)** | Python | `bandit -r src -q` | **0 alertas** | 0 médios/altos |
| **Código Morto** | Python | `vulture src --min-confidence 80` | **0 achados** | 0 |
| **Testes + Cobertura** | Python | `pytest --cov=src --cov-report=term-missing` | **26 passed · `87.96%` cobertura** | `>= 80%` |
| **Tipagem Estrita (TOP)** | TypeScript | `tsc --noEmit` | **0 erros** | 0 erros |
| **Testes Unitários, Propriedade & Formais** | TypeScript | `vitest run` | **5 arquivos, 12 passed** | 100% pass |
| **Verificação Formal (TLA+)** | TypeScript | `@ts-model-checker/core` | **`PASSED`** (`CircuitBreakerFallback`, `FinOpsBudgetCache`, `PromptLifecycleEvalGate`) | `PASSED` |
| **Auditorias de Segurança (Full Mode)** | Ambos + Infra | `/security-audit` (`run-1`→`run-4`) | **0 vulnerabilidades confirmadas** | 0 confirmadas |
| **Benchmark Core (Fase 6)** | Python | `tests/bench_engine.py` | **ONNX `0.6516 ms p99` · Cache `4.25 MiB` · FinOps `-63.32%`** | `< 20 ms p99`, `<= 12 MiB` |

---

## 2. Catálogo da Suíte de Testes

### 2.1 Python (`services/eval-obs-engine/tests/`)
1. **[test_fase0_contracts.py](../services/eval-obs-engine/tests/test_fase0_contracts.py):** Verifica sincronização entre `config.yaml` e `domain/constants.py`, valida os 4 JSON Schemas em `contracts/`, garante que `SemanticCacheSoA` cabe no cache L3 de `12 MiB` e testa confinamento de caminho em `scan_parquet`/`write_parquet`.
2. **[test_regression_fase1.py](../services/eval-obs-engine/tests/test_regression_fase1.py) & [test_properties_dop.py](../services/eval-obs-engine/tests/test_properties_dop.py):** Usa `Hypothesis` para validar geradores matemáticos de CPF/CNPJ/PAN Luhn, Order IDs de 11 dígitos (hard negatives), idempotência de `bronze_to_silver` e Golden Sets sem overlap entre treino e holdout.
3. **[test_fase2_evals.py](../services/eval-obs-engine/tests/test_fase2_evals.py):** Valida `Cohen's Kappa`, calibração do juiz (`>= 0.75`), detecção de regressão via `McNemar` + bootstrap, métricas JSON/tools/faithfulness e CLI `eval-gate` aprovando `v2_optimized` e bloqueando `v2_regressed`.
4. **[test_fase3_guardrails.py](../services/eval-obs-engine/tests/test_fase3_guardrails.py):** Testa redação PII/LGPD (incluindo CNPJ formatado `XX.XXX.XXX/XXXX-XX` e remoção de Unicode `Cf`), alçada comercial (`R$ 1.500,00` e `"crédito aprovado"`), exportação ONNX e red-teaming de `600` casos.
5. **[test_fase4_trace_analytics.py](../services/eval-obs-engine/tests/test_fase4_trace_analytics.py):** Valida rejeição de schema inválido em `trace_analytics` e ranqueamento automático de hotspots multi-turn (`refund_support` + `v2_regressed` nos turnos `2..5`).
6. **[test_fase5_dod_cache.py](../services/eval-obs-engine/tests/test_fase5_dod_cache.py):** Valida isolamento do `SemanticCacheSoA` por `(domain_id, prompt_version, scope_key)` e TTL, além das rotas FastAPI (`/health`, `/guardrails/check`, `/cache/lookup`, `/cache/insert`) com `503` fail-closed sem `LLMOPS_INTERNAL_API_TOKEN`, `has_verified_tool_approval=False` no servidor e bloqueio de injection no `/cache/insert`.

### 2.2 TypeScript (`services/llm-gateway/tests/`)
7. **[fase0.top.test.ts](../services/llm-gateway/tests/fase0.top.test.ts):** Testa promoção/rollback no `PromptLifecycle`, propriedades `fast-check` de não-negatividade + proteção contra `NaN` no `TokenBudget`, transições do `CircuitBreaker` e validação estrita Zod (rejeitando `role: "system"` do cliente).
8. **[fase2.eval-gate.test.ts](../services/llm-gateway/tests/fase2.eval-gate.test.ts):** Testa integração `parseEvalGateReport` → `PromptLifecycle`, bloqueando `v2_regressed` e `DOMAIN_MISMATCH`.
9. **[guardrails.redteam.test.ts](../services/llm-gateway/tests/guardrails.redteam.test.ts):** Valida `NFKC` + `\p{Cf}`, `REFUND_ALCADA_EXCEEDED` com separador de milhar (`R$ 1.500,00`), `CREDIT_UNAUTHORIZED_PROMISE` com acentuação PT-BR (`"crédito aprovado"`) e latência sub-milissegundo.
10. **[fase4.tracing.replay.test.ts](../services/llm-gateway/tests/fase4.tracing.replay.test.ts):** Valida `TraceSpan`, carregamento JSONL com `Zod` no `LocalTraceStore`, `replayFailedSession` offline e exportação para `holdout`.
11. **[fase5.formal-models.test.ts](../services/llm-gateway/tests/fase5.formal-models.test.ts):** Executa exploração exaustiva de estados com `@ts-model-checker/core` em `CircuitBreakerFallback` (`13` estados), `FinOpsBudgetCache` (`16` estados) e `PromptLifecycleEvalGate` (`6` estados).

---

## 3. Como Interpretar as Métricas

* **Cobertura Python (`87.96%`) & `import-linter` (`2/2 kept`):** Garante cobertura elevada mesmo após adicionar travas de `O_NOFOLLOW`, locks de thread e autenticação, assegurando mecanicamente que `domain/` e `transformations/` permanecem puros.
* **Guardrails ONNX (`0.6516 ms p99` vs. meta `20 ms`):** Classificador `TF-IDF + LogisticRegression` em CPU deixa `> 19 ms` de folga no orçamento de overhead sem precisar de GPU.
* **Footprint L3 do Cache Semântico (`4.25 MiB`):** Cabe integralmente no cache L3 de `12 MiB` da CPU (`SemanticCacheSoA`).
* **Economia FinOps (`-63.32%`):** Roteamento para `slm_local` + cache semântico reduz o custo simulado por 1k spans de `\$4.5901` (`v1_baseline`) para `\$1.6838` (`v2_optimized`).
* **Ciclo de Auditoria de Segurança (`run-1` → `run-4`):** Auditorias em modo completo identificaram e corrigiram `29` problemas confirmados em duas rodadas (`PR #8` e `PR #9`), encerrando com **0 vulnerabilidades confirmadas** e **0 pendências**.
