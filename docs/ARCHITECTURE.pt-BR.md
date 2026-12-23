> **Language / Idioma / 语言:** [English](ARCHITECTURE.md) | **Português (PT-BR)** | [简体中文 (ZH-CN)](ARCHITECTURE.zh-CN.md)

# Arquitetura da Plataforma — `llmops` (Do Negócio aos Ciclos, Hardware & Diferenciais)

> Este documento explica a arquitetura da plataforma de **LLMOps, Avaliação Contínua (Evals), Observabilidade & Guardrails** para o Super-App fictício **XYZ** (Pagamentos, Crédito, Operações de Lojistas e Analytics Semântico), detalhando todos os ciclos operacionais — incluindo o ciclo fechado de feedback de falhas — além de layout de memória, fronteiras de segurança e diferenciais mensuráveis.

---

## Nível 1 — Visão Executiva: Domínios & Escala Local-First

Operar LLMs em serviços financeiros e varejo sem governança gera regressões silenciosas (*schema drift* e alucinações de política), vazamentos LGPD/PII, *prompt injections* e explosão de custos com modelos *frontier*. A plataforma unifica **quatro domínios da XYZ** dentro de `<= 5.5 GiB` de RAM no modo Local-First ([MACHINE.md](../.docs/MACHINE.md)):

1. **`refund_support` (`domain_code = 0`):** Atendimento ao consumidor, cancelamentos e disputas Pix MED com alçada autônoma de **`<= R$ 200,00`** (`REFUND_ALCADA_EXCEEDED`).
2. **`credit_assistant` (`domain_code = 1`):** Elegibilidade, limites e renegociação bloqueando promessas de crédito sem ferramenta autorizada (`CREDIT_UNAUTHORIZED_PROMISE`).
3. **`merchant_ops` (`domain_code = 2`):** Copiloto operacional e conciliação para `600 mil` lojistas PJ (tier padrão `slm_local`).
4. **`semantic_analytics` (`domain_code = 3`):** Consultas somente leitura em métricas homologadas (`query_semantic_metric`, `list_certified_metrics`).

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
    TLA["models/\nProvas TLA+"] -.->|"Verifica"| TDOM
    INFRA["docker-compose.yml\nLangfuse + ClickHouse + Redis"] -.->|"Cloud / Staging"| PEFF
    INFRA -.-> TEFF
```

---

## Nível 2 — Divisão Híbrida & Contratos Compartilhados

Os dois serviços se comunicam por **4 JSON Schemas estritos** (`additionalProperties: false`) em [contracts/](../contracts/): [gateway_request.schema.json](../contracts/gateway_request.schema.json), [guardrail_verdict.schema.json](../contracts/guardrail_verdict.schema.json), [trace_span.schema.json](../contracts/trace_span.schema.json) e [eval_gate_report.schema.json](../contracts/eval_gate_report.schema.json).

| Serviço | Linguagem / Stack | Módulos Principais | Disciplina Arquitetural |
| :--- | :--- | :--- | :--- |
| **`services/llm-gateway`** | **TypeScript** (`strict: true`, Bun, Zod, `@ts-model-checker/core`) | `domain/` (`prompt-lifecycle.ts`, `finops-budget.ts`, `circuit-breaker.ts`), `gateway/` (`guardrail-prefilter.ts`, `model-router.ts`, `resilience.ts`, `eval-gate-loader.ts`), `observability/` (`tracer.ts`, `failure-replay.ts`), `effects/` (`trace-store.ts`), `index.ts` | **TOP:** *Branded types* (`EvalGateEvidence`, `AuthorizedBudgetLease`) tornam impossível pular Eval Gates ou estourar orçamentos FinOps em tempo de compilação. |
| **`services/eval-obs-engine`** | **Python 3.10** (`uv`, Polars, DuckDB, Numba, SciPy, scikit-learn, ONNX Runtime, FastAPI) | `domain/` (`pii_redactor.py`, `guardrail_policy.py`), `transformations/` (`silver_pipeline.py`, `eval_metrics.py`, `judge_calibration.py`, `ab_stats.py`, `trace_analytics.py`), `engine/` (`guardrails_onnx.py`, `semantic_cache_soa.py`), `effects/` (`io.py`, `api.py`, `eval_runner_io.py`, `redteam.py`, `cli.py`) | **DOP + DOD:** `import-linter` mantém `2/2` contratos proibindo `effects/` e `pandas` dentro de `domain/` e `transformations/`. |

---

## Nível 3 — Todos os 4 Ciclos Operacionais (Runtime, Eval Gate, Resiliência & Feedback Loop)

### Ciclo 1 — Ciclo Síncrono de Inferência, Guardrails, FinOps & Cache SoA (`< 20 ms p99`)
Toda requisição percorre uma esteira estrita de latência e segurança (`Gateway TS <= 6 ms` + `IPC <= 3 ms` + `Guardrails/Cache Python <= 11 ms`):

```mermaid
sequenceDiagram
    autonumber
    participant C as "Cliente / App"
    participant GW as "llm-gateway (TS)"
    participant PY as "eval-obs-engine (Py)"
    participant SC as "SemanticCacheSoA (L3)"
    participant PRV as "LLM / Fallback Chain"

    C->>GW: POST /v1/prefilter (mensagens sem role system)
    GW->>GW: Prefilter Rápido (NFKC + Cf + NFD + BRL) em TODOS os turnos
    GW->>GW: ModelRouter + FinOps reserveTokens (atômico, anti-NaN)
    GW->>PY: POST /guardrails/check (X-Internal-Token)
    PY->>PY: ONNX injection_clf (Lock) + PII BR + Policy (approval=False)
    GW->>PY: POST /cache/lookup (domain, prompt_version, scope_hash, now_ms servidor)
    PY->>SC: Busca cosseno Numba paralela (16.384 x 64 float32, RLock)
    alt Cache Hit (sim >= 0.88 & TTL válido)
        SC-->>GW: Resposta em cache (custo zero em LLM externo)
    else Cache Miss
        GW->>PRV: CircuitBreaker + Retry/Jitter + Tier Provider
        PRV-->>GW: Structured Output (validado com Zod)
        GW->>PY: POST /cache/insert (revalida guardrails na entrada e saída)
    end
    GW->>GW: settleTokens (idempotente por leaseId) + emite OTel TraceSpan
    GW-->>C: Resposta
```

### Ciclo 2 — Ciclo de Vida Governado de Prompts (`PromptLifecycle` + Eval Gate CI/CD)
Nenhum prompt alcança produção sem passar por calibração (`kappa >= 0.75`), métricas determinísticas e teste pareado de McNemar, selado em TypeScript por `Symbol` privado (`PROMPT_GATE_BRAND` em [prompt-lifecycle.ts](../services/llm-gateway/src/domain/prompt-lifecycle.ts)):

```mermaid
stateDiagram-v2
    [*] --> Draft
    Draft --> Evaluated: EvalGateReport (Zod + domainId + kappa >= 0.75)
    Evaluated --> CanaryAB: trafficPercent em (0, 100)
    CanaryAB --> Production: Sem regressao McNemar online
    Evaluated --> RolledBack: Falha de piso ou McNemar
    CanaryAB --> RolledBack: Regressao online detectada
    Production --> RolledBack: Drift ou incidente
```

### Ciclo 3 — Ciclo de Resiliência & Recuperação (`CircuitBreakerFallback`)
Falhas `429`/`503` de provedores externos não derrubam clientes. Comprovado exaustivamente em `@ts-model-checker/core` (`13` estados alcançáveis):

```mermaid
stateDiagram-v2
    [*] --> Closed
    Closed --> Open: Falhas consecutivas >= limiar
    Open --> HalfOpen: Cooldown expirado (zero envios diretos antes)
    HalfOpen --> Closed: Probe bem-sucedido
    HalfOpen --> Open: Probe falhou (Fallback Chain / Degradacao Graciosa)
```

### Ciclo 4 — Ciclo Fechado de Avaliação Contínua & Feedback Loop *(Diferencial Central)*
Em vez de rodar testes isolados apenas antes do primeiro deploy, a plataforma conecta **estatística offline**, **bloqueio no CI/CD**, **diagnóstico tabular de telemetria** e **replay determinístico** em um ciclo contínuo de retroalimentação:

```mermaid
flowchart LR
    GS["1. Golden Sets\ncalibration\nholdout"] --> CAL["2. Calibracao\nKappa >= 0.75\nJuiz vs Humano"]
    CAL --> DET["3. Avaliadores\nMcNemar A/B\nJSON + Tools"]
    DET --> CI["4. Eval Gate CI\nexit 0 vs 2\nBloqueia Bug"]
    CI --> FSM["5. FSM em TS\nEvalGate Seal\nCanary -> Prod"]
    FSM --> DIAG["6. Observa\nDiagnostics\nFailure Replay"]
    DIAG -->|"Replay -> Holdout"| GS
```

* **Etapas 1–4 (`effects/eval_runner_io.py`, `judge_calibration.py`, `eval_metrics.py`, `ab_stats.py`):** Separa estritamente `300` casos `calibration` de `900` casos `holdout` (`0%` overlap), exige `Cohen's Kappa >= 0.75` contra rótulos humanos antes de confiar no juiz, avalia JSON Schema, F1 de *tool calls* e fidelidade numérica em `R$`, e aplica teste bicaudal exato de McNemar (`p < 0.05`) + pisos de qualidade (`schema >= 0.96`, `hallucination <= 0.02`, `redteam >= 0.95`), retornando **exit code `2`** em [.github/workflows/eval-gate.yml](../.github/workflows/eval-gate.yml) se houver regressão (`v2_regressed`).
* **Etapa 5 (`prompt-lifecycle.ts`, `eval-gate-loader.ts`):** Só emite `EvalGateEvidence` quando `domainId` e `candidatePromptVersion` coincidem; regressões detectadas no `CanaryAB` acionam `rollbackPrompt` imediato.
* **Etapa 6 (`trace_analytics.py` + `failure-replay.ts`):** `llmops-engine trace-diagnostics` identifica via Polars/DuckDB os hotspots multi-turn (`refund_support` + `v2_regressed` nos turnos `2..5`), enquanto `replayFailedSession()` re-executa sessões gravadas offline com mocks de ferramentas e `exportFailureToGoldenCase()` converte incidentes reais diretamente em novos testes `holdout` — garantindo que nenhum bug volte a passar pelo próximo **Eval Gate**.

---

## Nível 4 — Diferenciais Arquiteturais, Ganhos & Benefícios Mensuráveis

| Diferencial | Implementação Técnica | Ganho / Benefício Comprovado |
| :--- | :--- | :--- |
| **1. Híbrido TOP + DOP + DOD** | *Branded types* + TLA+ em TS + DOP puro Polars (`import-linter`) + DOD Numba/ONNX em Python | Erros de estado/orçamento falham em compilação; zero `pandas` e baixo uso de RAM (**`254.97 MB`** RSS no benchmark). |
| **2. Flywheel Fechado de Evals & Replay** | Calibração `Kappa` + `McNemar` CI Gate + `trace-diagnostics` + `FailureReplayEngine` sem rede | Bloqueia `v2_regressed` (`exit 2`), isola hotspots multi-turn (`15,86%` alucinação / `18,74%` erro de tool) e automatiza regressão. |
| **3. Guardrails ONNX Sub-ms + Precisão LGPD** | `skl2onnx` (`66 KB`) com `threading.Lock` + `NFKC`/`Cf`/`NFD`/milhar BRL + redator CPF/CNPJ/Luhn | **`0.1653 ms p50` / `0.6516 ms p99`** (`30×` abaixo de `20 ms`) sem GPU, **`100%`** bloqueio adversarial e **`0%`** FP em Order IDs. |
| **4. Cache Semântico SoA Residente em L3** | `float32[16384, 64]` + `scope_hashes` (`blake2b`), `RLock`, reciclagem de IDs e Numba 12 threads | Cabe no L3 de `12 MiB` (**`4.2500 MiB`**), lookup **`4.68 ms p50`** e zero vazamento entre domínios/escopos/TTLs. |
| **5. Provas TLA+ & FinOps Agêntico** | Verificação BFS `@ts-model-checker/core` + tiering `slm_local` + leases atômicos anti-`NaN` | Provas **PASSED** (`CircuitBreakerFallback`, `FinOpsBudgetCache`, `PromptLifecycleEvalGate`) e **`63,32%` de economia** (`$4.59 → $1.68 / 1k`). |
| **6. Hardening Adversarial em 4 Rodadas** | Auditorias completas `/security-audit` (`run-1` → `run-4`, PRs #8 e #9) | `29` brechas eliminadas (`O_NOFOLLOW`, auth *fail-closed*, anti-Slowloris, prefilter *multi-turn*, `@sha256`, `LLMOPS_REQUIRE_ONNX=1`) → **`0` vulns**. |

---

## Nível 5 — Confinamento de Segurança & Supply Chain
* **Confinamento de Sistema de Arquivos (`effects/io.py`):** `read_text_safe`, `write_text_safe`, `write_bytes_safe`, `scan_parquet` e `run_redteam_suite` impõem `O_NOFOLLOW`, validação `base_dir`, bloqueio de symlinks, `os.replace` atômico e DuckDB com `enable_external_access=false`.
* **Containers & CI Supply Chain:** Dockerfiles não-root (`appuser` / `bun`), digests `@sha256` imutáveis em [docker-compose.yml](../docker-compose.yml), volume ONNX `:ro` com `LLMOPS_REQUIRE_ONNX=1`, ClickHouse/Redis/Postgres autenticados e CI com `contents: read` e Actions pinadas por SHA de 40 caracteres.
