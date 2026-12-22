> **Language / Idioma / 语言:** [English](README.md) | **Português (PT-BR)** | [简体中文 (ZH-CN)](README.zh-CN.md)

# XYZ LLMOps — Avaliação Contínua (Evals), Observabilidade & Guardrails

Plataforma corporativa de **LLMOps, Evals Contínuos, Observabilidade Multi-Turn, Guardrails (`< 20 ms p99`), FinOps e Resiliência** para o Super-App fictício **XYZ** (Marketplace & Conta Digital / Fintech), construída com arquitetura híbrida **TypeScript (`strict: true`, TOP + `@ts-model-checker/core`)** e **Python (`Polars` DOP + `ONNX Runtime`/`Numba` DOD)**, **Local-First** e pronta para escalar para **AWS, GCP e Azure**.

---

## 1. O Problema de Negócio

Com base na análise empírica de **856 vagas de engenharia** em **464 empresas**, **LLMOps, Evals, Observabilidade & Guardrails** empatou no 1º lugar de demanda geral (**157 vagas / 18,3%** em **115 empresas**). Materializado na **XYZ** (**200M interações/mês**, **65M usuários**, **600k lojistas PJ**, **2.000 cidades**), operar IA generativa sem governança expôs **cinco falhas críticas**:

1. **Regressões Silenciosas e Falta de Eval-Driven Development:** edições de prompts e trocas de modelo subiam sem *golden sets* versionados, calibração do *LLM-as-a-Judge* contra humanos (**Cohen's Kappa**), testes A/B pareados nem *gates* bloqueantes em CI/CD.
2. **Alucinações, Prompt Injection & Vazamento de PII (LGPD):** agentes ligados a APIs reais sofriam injeções ofuscadas com Unicode/NFKC, promessas comerciais indevidas (reembolsos `> R$ 200,00` ou crédito garantido sem ferramenta) e envio de PII brasileiro bruto (`CPF`, `CNPJ`, `Pix`, `PAN`, e-mail, telefone) para provedores externos.
3. **Falhas Multi-Turn & Tool Calling Irreproduzíveis:** cadeias multi-turn falhavam de forma intermitente sem tracing completo (`TTFT`/`TPOT`, `tool_calls[]`) nem motor determinístico de *replay* offline.
4. **Explosão de Custos FinOps & Latência:** enviar dúvidas repetitivas de lojistas diretamente para modelos *frontier* destruía a margem sem *model tiering*, *Token Budgets* atômicos nem cache semântico.
5. **Ausência de Resiliência & Hardening de Borda:** instabilidades `429`/`503` sem *circuit breakers*, *fallback chains*, validação estrita de contratos nem defesa contra desvios de concorrência/path/bypasses.

---

## 2. Visão Geral da Solução

A plataforma divide responsabilidades entre dois serviços fortemente contratados (`contracts/*.schema.json`) cobrindo os 4 domínios da XYZ (`refund_support`, `credit_assistant`, `merchant_ops`, `semantic_analytics`):

* **LLM Gateway (`services/llm-gateway/` — TypeScript `strict: true`, TOP):** impõe FSM `PromptLifecycle` verificada em compilação (`EvalGateEvidence`), *leases* atômicos em `FinOpsBudgetManager` (imune a `NaN` e dupla liquidação), `CircuitBreakerFallback`, prefilter rápido (`NFKC` + `\p{Cf}` + dobramento `NFD`), roteamento em `ModelRouter` (`slm_local` / `mid_tier` / `frontier`), tracing OTel/JSONL (`LocalTraceStore`), **`FailureReplayEngine`** offline e provas exaustivas em TLA+ via `@ts-model-checker/core`.
* **Eval & Observability Engine (`services/eval-obs-engine/` — Python 3.10, DOP + DOD):** gera telemetria fiel de **400.000 spans / 90 dias** e Golden Sets disjuntos em Parquet (`zstd`) + Polars + DuckDB (`O_NOFOLLOW`); roda CI `eval-gate` com `Cohen's Kappa` + `McNemar`; serve guardrails **ONNX Runtime** thread-safe (`66 KB`, `0.6516 ms p99`) + redação PII BR (`0%` FP em Order IDs); e acelera o cache semântico com um **buffer SoA em L3 via Numba** (`4.25 MiB`, isolado por `domain_id`, `prompt_version`, `scope_key` e TTL).

---

## 3. Documentação Detalhada por Tópico

### 3.1 Arquitetura da Plataforma (Do Negócio ao Cache L3)
Detalhamento em 4 níveis dos 4 domínios da XYZ, fronteira híbrida TypeScript/Python, 4 contratos JSON Schema, FSM `PromptLifecycle`, guardrails em camadas e controles de segurança.  

```mermaid
flowchart LR
    CLIENT["Cliente / App"] -->|"GatewayRequest"| GW["services/llm-gateway\n(TS strict · TOP + TLA+)"]
    GW -->|"Prefilter + FinOps\n+ CircuitBreaker + Replay"| CONTRACTS["contracts/*.schema.json\n(4 JSON Schemas estritos)"]
    CONTRACTS <-->|"FastAPI + X-Internal-Token"| PY["services/eval-obs-engine\n(Python 3.10 · DOP + DOD)"]
    PY -->|"Guardrails ONNX\n(0.65 ms p99)"| CACHE["SemanticCacheSoA\n(4.25 MiB L3 · Numba)"]
    PY <-->|"Polars / DuckDB\n(O_NOFOLLOW)"| DATA[".data/\nParquet ZSTD, Golden Sets & ONNX"]
    GW -.->|"Cloud / Staging"| CLOUD["docker-compose.yml\nLangfuse, ClickHouse, Postgres, Redis, Grafana"]
```

**Ver detalhes:** **[ARCHITECTURE.pt-BR.md](ARCHITECTURE.pt-BR.md)**

### 3.2 Arquitetura da Solução, Teoremas & Trade-Offs
Mapeia cada um dos 5 subproblemas de mercado às decisões de engenharia, resume os 5 teoremas invariantes verificados (`T1–T5`) e explica a escolha Local-First sem `pandas` mantendo o [docker-compose.yml](../docker-compose.yml) pronto para staging/cloud.  
**Ver detalhes:** **[SOLUTION.pt-BR.md](SOLUTION.pt-BR.md)**

### 3.3 Resultados Consolidados & Benchmarks
Números completos das Fases 0 a 6 (`Kappa = 0.823009`, `v2_optimized 95,0%` vs `v2_regressed 83,33%`, bloqueio Red-Team `100%`, ONNX `0.6516 ms p99`, cache SoA `4.25 MiB`, economia FinOps de `-63,32%`, pico `254.97 MB` RSS) e provas TLA+.  
**Ver detalhes:** **[RESULTS.pt-BR.md](RESULTS.pt-BR.md)**

### 3.4 Guia Passo a Passo de Testes
Instruções completas para gerar os dados de 90 dias, treinar o modelo ONNX, rodar `redteam`, `eval-gate` e `trace-diagnostics`, executar as suítes Python e TypeScript e rodar o `bench_engine.py`.  
**Ver detalhes:** **[HOW-TO-TEST.pt-BR.md](HOW-TO-TEST.pt-BR.md)**

### 3.5 Catálogo de Testes, Qualidade & Auditorias de Segurança
Inventário de todos os `26` testes Python (`87,96%` cobertura) e `12` testes TypeScript, gates estáticos (`ruff C901<=10`, `mypy --strict`, `import-linter`, `bandit`, `vulture`), TLA+, interpretação de métricas e resultados das auditorias `/security-audit` `run-1` → `run-4` (`0` vulnerabilidades confirmadas).  
**Ver detalhes:** **[QUALITY-TESTS.pt-BR.md](QUALITY-TESTS.pt-BR.md)**

### 3.6 Como Escalar para a Nuvem (AWS, GCP & Azure)
Blueprint de migração POC Local-First → Cloud trocando apenas adaptadores em `effects/` (`S3`/`GCS`/`ADLS`, `Redis` gerenciado, `Langfuse` com `Postgres` + `ClickHouse`, `Prometheus`/`Grafana`, `litellm-proxy` opcional, imagens `@sha256` e `LLMOPS_REQUIRE_ONNX=1`), além do workflow CI em [.github/workflows/eval-gate.yml](../.github/workflows/eval-gate.yml).  
**Ver detalhes:** **[HOW-SCALE-TO-CLOUD.pt-BR.md](HOW-SCALE-TO-CLOUD.pt-BR.md)**

---

## 4. Quickstart Local-First (Sem GPU / Sem APIs Pagas)

### 1. Python (`services/eval-obs-engine/`)
```bash
cd services/eval-obs-engine
uv sync --all-groups

# Gerar 400k spans (90 dias), Golden Sets e corpus adversarial
uv run llmops-engine generate --total-spans 400000
uv run llmops-engine silver

# Treinar classificador ONNX de prompt injection e rodar Red-Teaming (600 casos)
uv run llmops-engine train-guardrail
uv run llmops-engine redteam

# Rodar CI/CD Eval Gate (v2_optimized passa; v2_regressed bloqueado com exit 2)
uv run llmops-engine eval-gate --baseline v1_baseline --candidate v2_optimized
uv run llmops-engine trace-diagnostics --min-spans 200

# Benchmarks (ONNX Guardrails, Cache Semântico SoA L3, FinOps) e Quality Gates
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

### 3. Stack Cloud / Staging (`docker-compose.yml`)
```bash
docker compose up -d
# Opcional (Decision D3): LiteLLM Proxy como agregador upstream
docker compose --profile optional-litellm up -d
```
