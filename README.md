# XYZ LLMOps — Avaliação Contínua (Evals), Observabilidade & Guardrails

Plataforma corporativa de **LLMOps, Evals Contínuos, Observabilidade Multi-Turn, Guardrails (`< 20 ms p99`), FinOps e Resiliência** para o Super-App fictício **XYZ** (Marketplace & Conta Digital / Fintech), construída com arquitetura híbrida **TypeScript (`strict: true`, TOP + `@ts-model-checker/core`)** e **Python (`Polars` DOP + `ONNX Runtime`/`Numba` DOD)**.

* **Arquitetura & Decisões:** [docs/SOLUTION.md](./docs/SOLUTION.md)
* **Resultados & Benchmarks:** [docs/RESULTS.md](./docs/RESULTS.md)
* **CI/CD Quality & Eval Gate:** [.github/workflows/eval-gate.yml](./.github/workflows/eval-gate.yml)

---

## Quickstart Local-First (Sem GPU / Sem APIs Pagas)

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
