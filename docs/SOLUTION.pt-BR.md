> **Language / Idioma / 语言:** [English](SOLUTION.md) | **Português (PT-BR)** | [简体中文 (ZH-CN)](SOLUTION.zh-CN.md)

# Arquitetura da Solução (`SOLUTION.md`) — `ds/cases/llmops`

> **Case 02:** LLMOps, Avaliação Contínua (Evals), Observabilidade & Guardrails para o Super-App brasileiro fictício de Marketplace & Conta Digital **XYZ** (`refund_support`, `credit_assistant`, `merchant_ops`, `semantic_analytics`).

---

## 1. O Problema de Negócio

### 1.1 Embasamento Empírico & Contexto da **XYZ**
Antes de escrever qualquer código, uma análise empírica de **856 descrições reais de vagas de engenharia** em **464 empresas** (`14` verticais) mostrou que **LLMOps, Avaliação Contínua (Evals), Observabilidade & Guardrails (`LLMOPS_EVALS_GUARDRAILS`)** empatou em **1º lugar geral de demanda absoluta**: **157 vagas (18,3% do total)** em **115 empresas únicas** (com foco massivo em Engenharia de IA: `143` Eng. de IA, `9` Híbridas, `3` DS, `2` Outras). Excluindo consultorias generalistas, lideram **Serviços Financeiros & Fintech (#1, 15 vagas)**, **EdTech / SaaS B2B (#2, 13 vagas)** e **Varejo, Foodtech & Marketplaces (#3, 8 vagas)**.

A empresa fictícia **XYZ** materializa essa interseção como um **Super-App Brasileiro de Marketplace & Conta Digital / Fintech** em hiperescala nacional:
* **200 milhões de interações de LLM por mês** entre atendimento ao consumidor, suporte a lojistas PJ, concessão de crédito e analytics interno;
* **65 milhões de usuários finais** conectados e **600 mil estabelecimentos parceiros** em **2.000 cidades brasileiras**;
* **O Gargalo de Maturidade:** subir um protótipo de chatbot levava uma tarde; operá-lo em `200M/mês` sem Eval-Driven Development, guardrails `< 20 ms`, tracing multi-turn, FinOps e resiliência gerava **quedas silenciosas de qualidade, promessas financeiras vinculantes pelo CDC, exposição LGPD, MTTR elevado e explosão de custos com modelos *frontier***.

### 1.2 Restrição de Hardware & Realismo (POC Local-First)
Toda a POC e os benchmarks foram executados localmente sem GPU dedicada ([MACHINE.md](../.docs/MACHINE.md): `Intel Core i5-1235U`, `12` threads lógicas, cache L3 `12 MiB`, **`~5–7 GiB` de RAM livres**). Via **Downscaling Estatístico Fiel**, o simulador preserva contratos idênticos aos de produção (`contracts/*.schema.json`), Parquet `zstd`, layout SoA em L3 e grafos ONNX sobre **400.000 spans / 90 dias** em `12` clusters regionais — sem `pandas` nem containers pesados durante o desenvolvimento local.

---

## 2. Subproblemas & Soluções Implementadas

### Subproblema 1: Regressões Silenciosas & Ausência de *Eval-Driven Development*
* **Problema:** Times alteravam *system prompts*, trocavam versões de modelos ou ajustavam recuperadores sem *golden sets* versionados, sem calibração do *LLM-as-a-Judge* nem testes A/B estatísticos em CI/CD. Quebras de schema ou erros de elegibilidade só apareciam dias depois via reclamações no SAC.
* **Solução:**
  * Golden Sets versionados e disjuntos (`golden_eval_v1.jsonl` separado em `300 calibration` + `900 holdout` em `golden_sets_io.py`).
  * Calibração do juiz contra rótulos humanos via **Cohen's Kappa** (`judge_calibration.py`, piso `kappa >= 0.75`) somada a avaliadores determinísticos (`eval_metrics.py`: aderência JSON, F1 de *tool calls* e fidelidade numérica monetária).
  * Teste binomial pareado de **McNemar** & **Bootstrap CI** (`ab_stats.py`) conectados ao CLI `llmops-engine eval-gate`, ao workflow [.github/workflows/eval-gate.yml](../.github/workflows/eval-gate.yml) e à FSM tipada `PromptLifecycle` (`prompt-lifecycle.ts`, validando `domainId` e `candidatePromptVersion` via `Zod` antes de cunhar `EvalGateEvidence` selado por `Symbol`).
* **Resultado Medido:** `Kappa = 0.823009` (`>= 0.75`); **`v2_optimized`** (`95,0%` vs `88,56%`, `p = 0.0`, `schema = 98,33%`, `alucinação = 0,0`) é aprovado (`exit 0`), enquanto **`v2_regressed`** (`83,33%`, `p = 6.4e-05`, `alucinação = 16,67%`) é bloqueado automaticamente (`exit 2`).

### Subproblema 2: Alucinações, *Prompt Injection* & Vazamento de PII (LGPD)
* **Problema:** Agentes ligados a APIs de pedidos e crédito sofriam injeções diretas/indiretas (incluindo homóglifos NFKC, caracteres de formato invisíveis e português acentuado), alucinações comerciais vinculantes (ex.: prometer estorno de **R$ 850,00** ou crédito garantido sem alçada) e envio de PII brasileiro bruto (**CPF, CNPJ, chave Pix, cartão PAN, e-mail, telefone**) para APIs externas — enquanto regex ingênuas geravam falsos positivos em Order IDs de 11 dígitos.
* **Solução:**
  * **Prefilter Rápido TypeScript (`guardrail-prefilter.ts`) + Inspeção HTTP (`index.ts`):** limita entrada (`16.384` chars), aplica `NFKC`, remove toda a categoria Unicode `Cf`, dobra diacríticos `NFD`, interpreta separadores de milhar PT-BR/EN (`R$ 1.500,00`), impõe alçadas (`refund_support <= R$ 200,00`, bloqueio em `credit_assistant`) e inspeciona **todas** as mensagens em fluxos *multi-turn*.
  * **Worker Python ONNX + PII (`guardrails_onnx.py`, `pii_redactor.py`, `api.py`):** classificador `TF-IDF + LogisticRegression` exportado via `skl2onnx` (`injection_clf.onnx`, `66 KB`) protegido por `threading.Lock`, redator matemático de CPF/CNPJ (incluindo `XX.XXX.XXX/XXXX-XX`) + Luhn PAN + Pix UUID com zero falsos positivos em Order IDs, `has_verified_tool_approval=False` forçado no servidor e Red-Teaming contínuo de `600` casos holdout (`redteam.py`).
* **Inspeção HTTP (`index.ts`) & Prefilter:** garante recusa de mensagens com `role: "system"` enviadas pelo cliente e inspeção em todos os turnos da conversa antes do roteamento.
* **Resultado Medido:** **`100%`** de bloqueio adversarial, **`100%`** de redação PII, **`0%`** de falso positivo em Order IDs e latência em CPU de **`0.1653 ms p50` / `0.6516 ms p99`** (`30×` abaixo do teto `< 20 ms p99`).

### Subproblema 3: Falhas Imprevisíveis em Fluxos *Multi-Turn* & *Tool Calling*
* **Problema:** Em conversas de 4 a 10 turnos encadeando ferramentas (`lookup_order`, `issue_refund`, `query_semantic_metric`), erros intermitentes de argumentos, perda de contexto ou loops não eram reproduzíveis localmente, elevando o MTTR.
* **Solução:**
  * **Tracing OTel/Langfuse Estruturado (`tracer.ts`, `trace-store.ts`):** gera spans validados (`TraceSpanSchema`) com `trace_id`, `span_id`, `parent_span_id`, `prompt_version`, `TTFT`, `TPOT`, `tool_calls[]` e sessões validadas por `RecordedSessionSchema`.
  * **Replay Determinístico (`failure-replay.ts`) + Diagnóstico Polars/DuckDB (`trace_analytics.py`):** `llmops-engine trace-diagnostics` ranqueia hotspots por `(domain_id, prompt_version, turn_idx)` e `replayFailedSession()` re-executa falhas offline com mocks gravados, exportando incidentes direto para o Golden Set `holdout` (`exportFailureToGoldenCase()`).
* **Resultado Medido:** Isolou automaticamente os top 4 hotspots (`refund_support` + `v2_regressed` nos turnos `2..5`, até `15,86%` de alucinação e `18,74%` de erro em tool) com replay zero-rede.

### Subproblema 4: Explosão de Custos & Latência (*Agentic FinOps*)
* **Problema:** Enviar dúvidas repetitivas de lojistas (*"prazo do repasse D+1"*) para modelos *frontier* caros e lentos destruía a margem unitária e degradava `TTFT`/`TPOT` na escala de `200M/mês`.
* **Solução:**
  * **Gateway FinOps (`model-router.ts`, `finops-budget.ts`):** roteamento por tiers (`slm_local` / `mid_tier` / `frontier`) ignorando `requested_tier` de clientes não confiáveis e *leases* atômicos de tokens (`reserveTokens` / `settleTokens`, imunes a `NaN` e dupla liquidação).
  * **Cache Semântico SoA L3 (`semantic_cache_soa.py`):** compacta vetores `float32[16384, 64]` + `domain_codes`, `prompt_ids` (com reciclagem), `scope_hashes` (`blake2b`) e `expires_at_ms` (clock do servidor) em arrays contíguos pesquisados em paralelo via **Numba `@njit(parallel=True)`** sob `threading.RLock`.
* **Resultado Medido:** Footprint quente de **`4,2500 MiB`** (dentro dos `12 MiB` de L3), lookup de **`4.68 ms p50`** (`100%` hit no benchmark) e redução de custo de **`63,32%`** (`$4.5901 → $1.6838` por 1k spans).

### Subproblema 5: Ausência de Resiliência & *Hardening* em Produção
* **Problema:** Indisponibilidades `429`/`503` de provedores externos derrubavam fluxos de `65M` de usuários por falta de *circuit breakers*, *fallbacks*, contratos rígidos e blindagem de borda.
* **Solução:**
  * **Circuit Breaker & Fallbacks (`resilience.ts`, `circuit-breaker.ts`):** FSM `Closed → Open → HalfOpen`, retry exponencial com *jitter*, cadeia de fallback multi-provedor e validação `.strict()` com Zod/Pydantic.
  * **Verificação Formal (`@ts-model-checker/core`) & 4 Auditorias (`/security-audit` `run-1` → `run-4`):** provas TLA+ exaustivas somadas a autenticação `X-Internal-Token` *fail-closed*, timeouts HTTP anti-Slowloris, confinamento `O_NOFOLLOW`, Dockerfiles não-root com `@sha256` e `LLMOPS_REQUIRE_ONNX=1`.
* **Resultado Medido:** `CircuitBreakerFallback` (`13` estados), `FinOpsBudgetCache` (`16` estados) e `PromptLifecycleEvalGate` (`6` estados) **PASSED** em TLA+; **0 vulnerabilidades confirmadas** após os PRs #8 e #9.

---

## 3. Teoremas Invariantes (TOP) & Evolução Local-First → Cloud

* **T1 (Pureza DOP):** `import-linter` mantém `2/2` contratos proibindo `effects` e `pandas` em `domain/` e `transformations/`.
* **T2 (Eval Gate):** `PromptLifecycleEvalGate` + `evaluatePrompt()` tornam irrepresentável em compilação promover um prompt sem evidência válida.
* **T3 (Segurança & Alçada):** `GuardrailsOnnxEngine` + `pii_redactor.py` provam `100%` de redação PII válida e `0%` de falso positivo em Order IDs via `Hypothesis`.
* **T4 (FinOps & Isolamento):** `FinOpsBudgetCache` + `fast-check` provam `remainingTokens ∈ [0, dailyLimitTokens]` e zero *cache hits* cruzados ou expirados.
* **T5 (Resiliência):** `CircuitBreakerFallback` + `fast-check` provam zero envio direto em `OPEN` antes do cooldown e término sem deadlock.

Para Cloud/Staging, o [docker-compose.yml](../docker-compose.yml) conecta `Langfuse + ClickHouse + PostgreSQL + Redis + Prometheus + Grafana` + ambos os serviços pinados por `@sha256` (com `litellm-proxy` opcional), trocando apenas adaptadores em `effects/` ([HOW-SCALE-TO-CLOUD.pt-BR.md](HOW-SCALE-TO-CLOUD.pt-BR.md)).
