> **Language / Idioma / 语言:** [English](ARCHITECTURE.md) | **Português (PT-BR)** | [简体中文 (ZH-CN)](ARCHITECTURE.zh-CN.md)

# Arquitetura da Plataforma — `llmops` (Do Negócio ao Hardware)

> Este documento explica a arquitetura da plataforma de **LLMOps, Avaliação Contínua (Evals), Observabilidade & Guardrails** para o Super-App fictício **XYZ** (Pagamentos, Crédito, Operações de Lojistas e Analytics Semântico), partindo dos domínios de negócio até o layout de memória, contratos e fronteiras de segurança.

---

## Nível 1 — Visão Executiva: O que é a Plataforma e Quem a Utiliza?

Operar LLMs em serviços financeiros e varejo sem governança causa três falhas: regressões silenciosas de prompts (*schema drift* ou alucinações de política), vazamentos de PII/LGPD e *prompt injections*, além de explosão de custos com modelos *frontier*.

A plataforma `llmops` centraliza **quatro domínios de negócio** em uma arquitetura **Local-First** (`<= 5.5 GiB` de RAM em `.docs/MACHINE.md`):

1. **`refund_support` (`domain_code = 0`):** Atendimento ao consumidor, cancelamentos, reembolsos e disputas MED, com limite autônomo de **`<= R$ 200,00`** (`REFUND_ALCADA_EXCEEDED`).
2. **`credit_assistant` (`domain_code = 1`):** Elegibilidade, limites e renegociação de crédito, bloqueando aprovações ou promessas indevidas (`CREDIT_UNAUTHORIZED_PROMISE`).
3. **`merchant_ops` (`domain_code = 2`):** Copiloto operacional e conciliação de repasses para lojistas PJ (tier padrão `slm_local`).
4. **`semantic_analytics` (`domain_code = 3`):** Consultas somente leitura sobre métricas homologadas (`query_semantic_metric`, `list_certified_metrics`).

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
    TLA["models/\nProvas TLA+"] -.->|"Verifica"| TDOM
    INFRA["docker-compose.yml\nLangfuse + ClickHouse + Redis"] -.->|"Cloud / Staging"| PEFF
    INFRA -.-> TEFF
```

---

## Nível 2 — Divisão Híbrida (`llm-gateway` em TypeScript + `eval-obs-engine` em Python)

Os dois serviços se comunicam por 4 JSON Schemas estritos (`additionalProperties: false`) em [contracts/](../contracts/):
* [gateway_request.schema.json](../contracts/gateway_request.schema.json)
* [guardrail_verdict.schema.json](../contracts/guardrail_verdict.schema.json)
* [trace_span.schema.json](../contracts/trace_span.schema.json)
* [eval_gate_report.schema.json](../contracts/eval_gate_report.schema.json)

| Serviço | Linguagem / Stack | Responsabilidade Principal | Disciplina Arquitetural |
| :--- | :--- | :--- | :--- |
| **`services/llm-gateway`** | **TypeScript** (`strict: true`, Bun, Zod, `@ts-model-checker/core`) | Entrypoint HTTP (`src/index.ts`), prefilter rápido (`guardrail-prefilter.ts`), FSM `PromptLifecycle`, `FinOpsBudgetManager`, `CircuitBreaker`, `ModelRouter`, tracing OTel e replay (`trace-store.ts`, `failure-replay.ts`). | **Theorem-Oriented Programming (TOP):** *branded types* (`EvalGateEvidence`, `AuthorizedBudgetLease`) tornam impossível pular Eval Gates ou estourar orçamento FinOps em tempo de compilação. |
| **`services/eval-obs-engine`** | **Python 3.10** (`uv`, Polars, DuckDB, Numba, SciPy, scikit-learn, ONNX Runtime, FastAPI) | Simulador de telemetria 90 dias (`400k` spans), pipeline `Bronze → Silver` Parquet ZSTD, Eval Gate (`Cohen's Kappa` + `McNemar`), Guardrails ONNX + redator PII, `SemanticCacheSoA` e `trace_analytics`. | **Data-Oriented Programming (DOP) & DOD:** `import-linter` garante que `domain/` e `transformations/` nunca importem `effects/` ou `pandas`. |

---

## Nível 3 — Fluxos Principais (Estado, Guardrails, Cache & Replay)

### 3.1 Ciclo de Vida de Prompts em CI/CD (`PromptLifecycle` FSM)
Nenhum prompt vai para produção sem passar pelos gates estatísticos e de segurança no `eval-gate` e validar `domain_id` + `candidate_prompt_version` em [prompt-lifecycle.ts](../services/llm-gateway/src/domain/prompt-lifecycle.ts):

```mermaid
stateDiagram-v2
    [*] --> Draft
    Draft --> Evaluated: EvalGateReport (kappa >= 0.75, schema >= 0.96, hallucination <= 0.02, redteam >= 0.95)
    Evaluated --> CanaryAB: trafficPercent em [1..50]
    CanaryAB --> Production: Sem regressao McNemar online
    Evaluated --> RolledBack: Regressao
    CanaryAB --> RolledBack: Regressao online detectada
    Production --> RolledBack: Drift / incidente
```

### 3.2 Guardrails em Camadas & Orçamento de `<= 20 ms p99`
1. **Prefilter TypeScript (`guardrail-prefilter.ts`):** Limita a entrada a `16.384` chars, aplica `NFKC` + remove caracteres `Cf` (`\p{Cf}`), dobra diacríticos (`NFD` sem `\p{Mn}`), verifica *injections* e políticas PT-BR/EN (incluindo separadores de milhar como `R$ 1.500,00`), inspecionando **todas** as mensagens em requisições multi-turn.
2. **Worker Python ONNX + PII (`effects/api.py`, `engine/guardrails_onnx.py`):** Autentica via `X-Internal-Token` (`hmac.compare_digest`, fail-closed `503` se não configurado), serializa inferência ONNX (`injection_clf.onnx`, `66 KB`, `threading.Lock`), mascara CPF, CNPJ (incluindo `XX.XXX.XXX/XXXX-XX`), PAN Luhn, Pix UUID, E-mail e Telefone BR preservando Order IDs de 11 dígitos, e força `has_verified_tool_approval=False` no servidor.
3. **Cache Semântico L3 (`engine/semantic_cache_soa.py`):** Mantém `16.384 × 64` `float32` + `domain_codes`, `prompt_ids`, `scope_hashes` (`blake2b`), `expires_at_ms` (clock do servidor), `hit_counts` e `occupied` em arrays NumPy contíguos (**`4,25 MiB`** no cache L3 de `12 MiB`), protegidos por `threading.RLock` e isolados por `(domain_id, prompt_version, scope_key, TTL)`.

### 3.3 Diagnóstico Multi-Turn & Replay Determinístico
* **Python (`transformations/trace_analytics.py`):** Agrupa `silver/traces.parquet` por `(domain_id, prompt_version, turn_idx)` para ranquear *hotspots* (`refund_support` + `v2_regressed` nos turnos `2..5`).
* **TypeScript (`effects/trace-store.ts`, `observability/failure-replay.ts`):** Valida sessões `RecordedSession` com `Zod`, re-executa falhas offline usando mocks gravados e exporta regressões para o Golden Set `holdout`.

---

## Nível 4 — Resumo de Hardening de Segurança
* **Confinamento de Caminhos & Symlinks (`effects/io.py`):** `read_text_safe`, `write_text_safe`, `write_bytes_safe` e `scan_parquet` aplicam `O_NOFOLLOW`, confinamento em `base_dir`, `os.replace` atômico e DuckDB com `enable_external_access=false`.
* **Supply Chain de Containers & CI:** Dockerfiles executam como não-root (`appuser` / `bun`), todas as imagens usam digests `@sha256` imutáveis, `eval-obs-engine` inicia fail-closed com `LLMOPS_REQUIRE_ONNX=1`, ClickHouse/Redis/Postgres exigem senha e `.github/workflows/eval-gate.yml` usa `contents: read` com Actions pinadas por SHA de 40 caracteres.
