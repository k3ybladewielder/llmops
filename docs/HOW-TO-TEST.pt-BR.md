> **Language / Idioma / 语言:** [English](HOW-TO-TEST.md) | **Português (PT-BR)** | [简体中文 (ZH-CN)](HOW-TO-TEST.zh-CN.md)

# Guia Completo de Testes — `llmops` (Passo a Passo do Zero)

> Este guia detalha como gerar o dataset sintético de 90 dias, executar as suítes automatizadas de testes e segurança em Python e TypeScript, rodar o Eval Gate e Red-Teaming e executar o benchmark de performance.

---

## 0. Visão Geral dos Serviços

Em `cases/llmops/services/`:
* **`eval-obs-engine` (Python 3.10 + `uv`):** gerador de telemetria sintética, pipeline DOP `Bronze → Silver`, estatísticas do Eval Gate (`Cohen's Kappa` + `McNemar`), Guardrails ONNX + redator PII e `SemanticCacheSoA`.
* **`llm-gateway` (TypeScript + `bun`):** contratos TOP de domínio, `PromptLifecycle`, `FinOpsBudgetManager`, `CircuitBreaker`, `guardrail-prefilter`, `FailureReplayEngine`, verificação formal `@ts-model-checker/core` e entrypoint HTTP.

---

## 1. Gerar Dados Sintéticos, Golden Sets & Guardrail ONNX

Em `cases/llmops/services/eval-obs-engine`:

```bash
cd cases/llmops/services/eval-obs-engine

# 1) Gerar 400.000 spans (90 dias), sessões de replay e Golden Sets
uv run llmops-engine generate --total-spans 400000

# 2) Executar pipeline puro DOP Bronze -> Silver
uv run llmops-engine silver

# 3) Treinar TF-IDF + LogisticRegression e exportar injection_clf.onnx (66 KB)
uv run llmops-engine train-guardrail
```

*(Nota: `--total-spans` é limitado a `[1, 5_000_000]` para evitar crashes negativos ou OOM.)*

---

## 2. Executar Eval Gate CI/CD, Red-Team & Diagnóstico de Traces

No mesmo diretório `services/eval-obs-engine`:

```bash
# 1) Suíte Red-Team (600 casos holdout adversariais + PII + hard negatives)
uv run llmops-engine redteam

# 2) Eval Gate: v2_optimized deve PASSAR (exit 0)
uv run llmops-engine eval-gate --baseline v1_baseline --candidate v2_optimized

# 3) Eval Gate: v2_regressed deve FALHAR (exit 2)
uv run llmops-engine eval-gate --baseline v1_baseline --candidate v2_regressed

# 4) Diagnóstico de hotspots multi-turn via DuckDB + DOP
uv run llmops-engine trace-diagnostics --min-spans 200
```

---

## 3. Executar Todos os Quality & Security Gates

### 3.1 Lado Python (`services/eval-obs-engine`)

```bash
cd cases/llmops/services/eval-obs-engine
uv run ruff check src tests
uv run mypy --strict src tests
uv run lint-imports
uv run bandit -r src -q
uv run vulture src --min-confidence 80
uv run pytest --cov=src --cov-report=term-missing -v
```

*(Em ambientes offline/sandbox sem acesso à rede, adicione `--offline` após `uv run`.)*

**O que cada comando garante:**
* `ruff check`: estilo, imports não usados e complexidade ciclomática (`C901 <= 10`).
* `mypy --strict`: tipagem estrita em todos os `36` arquivos de código e teste.
* `lint-imports`: verifica os 2 contratos de pureza DOP (`domain` e `transformations` nunca importam `effects` ou `pandas`).
* `bandit` e `vulture`: varredura SAST (`0` alertas) e detecção de código morto (`0` achados).
* `pytest --cov=src`: executa todos os **26 testes** em `7` módulos exigindo **`>= 80%`** de cobertura.

### 3.2 Lado TypeScript (`services/llm-gateway`)

```bash
cd cases/llmops/services/llm-gateway
bun run typecheck
bun run test
```

**O que cada comando garante:**
* `bun run typecheck` (`tsc --noEmit`): garante `strict: true`, `noUncheckedIndexedAccess`, `exactOptionalPropertyTypes` e invariantes TOP com *branded types*.
* `bun run test` (`vitest run`): executa **12 testes** em `5` arquivos (`fase0.top.test.ts`, `fase2.eval-gate.test.ts`, `guardrails.redteam.test.ts`, `fase4.tracing.replay.test.ts`, `fase5.formal-models.test.ts`), incluindo propriedades `fast-check` e model checking TLA+ via `@ts-model-checker/core`.
* *(Opcional: `bun run test:tia` executa apenas os testes impactados por alterações no Git.)*

---

## 4. Executar o Benchmark de Performance & L3 Cache

Após rodar `generate`, `silver` e `train-guardrail`:

```bash
cd cases/llmops/services/eval-obs-engine
uv run python tests/bench_engine.py
```

Mede latência do `GuardrailsOnnxEngine` (`p50`/`p95`/`p99` em `2.000` iterações), footprint de memória quente do `SemanticCacheSoA` (`MiB`) e latência de lookup em `16.384` slots, economia FinOps (`v1_baseline` vs `v2_optimized` em `400k` spans) e pico de RSS (`MB`).
