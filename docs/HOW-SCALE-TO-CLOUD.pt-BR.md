> **Language / Idioma / 语言:** [English](HOW-SCALE-TO-CLOUD.md) | **Português (PT-BR)** | [简体中文 (ZH-CN)](HOW-SCALE-TO-CLOUD.zh-CN.md)

# Como Escalar a POC para a Cloud (AWS, GCP e Azure)

> Este guia mostra **como transformar a plataforma XYZ LLMOps que roda no seu notebook hoje (`Local-First`) em uma plataforma corporativa em nuvem**, explicando **quais serviços usar**, **por quê**, **quando migrar** e **o que muda no código e na configuração**.

---

## 1. Visão Geral: Do Seu Notebook para a Cloud

Na **POC atual (`Local-First`)**, tudo roda como processos locais leves dentro do orçamento de `~5.5 GiB` de RAM em `.docs/MACHINE.md`:
* Arquivos **Parquet (ZSTD)** e **JSONL** em `.data/` atuam como Data Lake de telemetria (`bronze/`, `silver/`, `gold/`, `golden_sets/`).
* Um buffer **Structure-of-Arrays** em L3 (`SemanticCacheSoA`, `16.384` slots) oferece cache semântico sub-milissegundo isolado por `(domain_id, prompt_version, scope_key)` e TTL.
* `GuardrailsOnnxEngine` executa **ONNX Runtime** local (`injection_clf.onnx`) + redação de PII/LGPD + políticas comerciais na CPU.
* O **LLM Gateway (TypeScript / Bun)** e a **Eval & Observability Engine (Python / FastAPI)** rodam localmente sem containers.

Em **Produção na Cloud**, múltiplas réplicas rodam em paralelo atrás de um Load Balancer: o estado em memória de `SemanticCacheSoA`, `FinOpsBudgetManager` e `LocalTraceStore` precisa ser externalizado. Por isso o [docker-compose.yml](../docker-compose.yml) separa cada responsabilidade:

```mermaid
flowchart TB
    LB["Load Balancer / API Gateway\n(HTTPS)"] --> GW["LLM Gateway\n(TypeScript / Bun)"]
    GW -->|"Guardrails & Cache\n(X-Internal-Token)"| ENG["Eval & Obs Engine\n(Python + ONNX)"]
    GW <-->|"FinOps & Estado\nDistribuído"| REDIS["Redis Gerenciado"]
    ENG <-->|"injection_clf.onnx\n(Somente Leitura)"| OBJ["Object Storage\n(S3 / GCS / ADLS)"]
    GW & ENG -->|"Spans OTel\n& Traces"| LF["Langfuse\n(Postgres + ClickHouse)"]
    GW & ENG -->|"Métricas de Latência\n& Custo"| OBS["Prometheus\n& Grafana"]
    BATCH["CI/CD Eval Gate\n& Replay Batch"] -->|"Parquet ZSTD"| OBJ
    GW -.->|"Proxy Multi-Provider\nOpcional (Decisão D3)"| LITE["LiteLLM Proxy"]
```

---

## 2. Mapeamento de Serviços: POC Local vs. Docker Compose vs. AWS, GCP e Azure

| Papel na Plataforma | POC Local (Atual) | Docker Compose (Staging) | **AWS** (Amazon) | **GCP** (Google Cloud) | **Azure** (Microsoft) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **1. Data Lake & Artefatos ONNX** | `.data/` (`.parquet`, `.jsonl`, `.onnx`) | Bind mount `:ro` (`./.data/models_onnx`) | **Amazon S3** | **Google Cloud Storage (GCS)** | **Azure Data Lake Storage (ADLS Gen2)** |
| **2. Cache Distribuído & Estado FinOps** | `SemanticCacheSoA` (RAM) + `FinOpsBudgetManager` | `redis:7-alpine` (`--requirepass`) | **Amazon ElastiCache for Redis** | **Cloud Memorystore for Redis** | **Azure Cache for Redis** |
| **3. Observabilidade LLM & Prompts** | `LocalTraceStore` (`.jsonl`) + DuckDB | `langfuse:3.12.0` + `postgres:16-alpine` + `clickhouse:24.8-alpine` | **Langfuse em ECS/EKS + RDS + ClickHouse Cloud** | **Langfuse em Cloud Run/GKE + Cloud SQL + ClickHouse** | **Langfuse em ACA/AKS + Azure PostgreSQL + ClickHouse** |
| **4. Containers de Aplicação (`llm-gateway` + `eval-obs-engine`)** | Processos locais (`bun` + `uv`) | Serviços Docker (`non-root`, pinados `@sha256`) | **AWS ECS (Fargate)** ou **EKS** | **Google Cloud Run** ou **GKE** | **Azure Container Apps** ou **AKS** |
| **5. Registry de Imagens** | Build local | Build local | **Amazon ECR** | **Artifact Registry** | **Azure Container Registry (ACR)** |
| **6. Métricas & Dashboards (`p99`, Cache Hit, Custo)** | CLI `traces` + DuckDB | `prometheus` + `grafana` | **Amazon Managed Prometheus + Grafana** | **Cloud Monitoring + Managed Prometheus** | **Azure Monitor + Managed Grafana** |
| **7. Evals Contínuos & Red-Teaming** | CLI `llmops-engine` + GitHub Actions | Worker Agendado / CI | **AWS Batch** / **ECS Scheduled Tasks** | **Cloud Run Jobs** / **Cloud Scheduler** | **Azure Container Apps Jobs** |
| **8. Proxy Multi-Provider (Opcional)** | `ProviderAdapter` TS direto | `litellm-proxy` (perfil `optional-litellm`) | **LiteLLM em ECS** ou **Amazon Bedrock Gateway** | **LiteLLM em Cloud Run** ou **Vertex AI** | **LiteLLM em ACA** ou **Azure AI Foundry** |

---

## 3. O que Muda no Código? (Isolamento DOP)

Graças à separação **DOP** (`domain/`, `transformations/`, `effects/`) e **TOP** (`PromptLifecycle`, `FinOpsBudget`, `CircuitBreaker`), **nenhuma regra de guardrail, redação PII, teste de McNemar/kappa ou gate de prompt muda ao ir para a nuvem**. Apenas os adaptadores de borda em `effects/` são trocados:

1. **Storage Parquet & Replay (`services/eval-obs-engine/src/llmops_engine/effects/io.py`):**
   * *Hoje:* `scan_parquet` e `read_text_safe` leem `.data/` com `_validate_path` e `O_NOFOLLOW`.
   * *Na Cloud:* passe URIs `s3://...`, `gs://...` ou `abfss://...` com credenciais IAM para **Polars** e **DuckDB** lerem Parquet ZSTD direto do Object Storage.
2. **Cache Semântico & Leases FinOps (`semantic_cache_soa.py` & `finops-budget.ts`):**
   * *Hoje:* `SemanticCacheSoA` usa arrays NumPy em RAM e `FinOpsBudgetManager` usa `Map` em memória.
   * *Na Cloud:* substitua por **Redis** com operações atômicas (`Lua` / `HSET` + `DECRBY`), mantendo os mesmos contratos de `scope_key`, `domain_id`, `prompt_version` e `AuthorizedBudgetLease`.
3. **Persistência de Traces (`services/llm-gateway/src/effects/trace-store.ts`):**
   * *Hoje:* `LocalTraceStore` grava JSONL local.
   * *Na Cloud:* envie spans via OTLP/HTTP para **Langfuse** (**PostgreSQL** + **ClickHouse**) e exponha métricas para o **Prometheus**.
4. **Artefato ONNX (`LLMOPS_REQUIRE_ONNX=1`):**
   * *Hoje / Staging:* [docker-compose.yml](../docker-compose.yml) define `LLMOPS_REQUIRE_ONNX: "1"` e monta `./.data/models_onnx:/app/.data/models_onnx:ro`.
   * *Na Cloud:* baixe `injection_clf.onnx` assinado do **S3 / GCS / ACR** em volume somente leitura (ou embuta o modelo validado na imagem imutável) mantendo inicialização **fail-closed**.
5. **Segredos & Autenticação Interna:**
   * Injete `LLMOPS_INTERNAL_API_TOKEN`, `POSTGRES_PASSWORD`, `CLICKHOUSE_PASSWORD`, `REDIS_PASSWORD`, `NEXTAUTH_SECRET` e `LANGFUSE_SALT` via **AWS Secrets Manager**, **GCP Secret Manager** ou **Azure Key Vault**.

---

## 4. Passo a Passo Genérico para Qualquer Cloud

1. **Gerar o modelo ONNX e testar o Compose localmente (`>= 16 GiB` RAM ou VM de staging):**
   ```bash
   cd cases/llmops/services/eval-obs-engine
   uv run llmops-engine generate --total-spans 10000
   uv run llmops-engine train-guardrail
   cd ../..
   docker compose up --build
   ```
2. **Provisionar os recursos stateful em sub-rede privada:** Object Storage, **PostgreSQL**, **ClickHouse** e **Redis** na mesma região/zona.
3. **Publicar ambas as imagens pinadas por `@sha256`:** [eval-obs-engine/Dockerfile](../services/eval-obs-engine/Dockerfile) (`8001`) e [llm-gateway/Dockerfile](../services/llm-gateway/Dockerfile) (`8080`).
4. **Fazer deploy com rede privada:** deixe `eval-obs-engine`, `postgres`, `clickhouse` e `redis` apenas em sub-redes privadas; exponha apenas o `llm-gateway` atrás de um Load Balancer HTTPS exigindo `LLMOPS_INTERNAL_API_TOKEN` e `LLMOPS_REQUIRE_ONNX=1`.
5. **Conectar CI/CD Eval Gate e Autoscaling:** mantenha [.github/workflows/eval-gate.yml](../.github/workflows/eval-gate.yml) bloqueando regressões e configure autoscaling em `CPU > 60%` ou `p99 > 15 ms`.

---

## 5. Guias por Provedor (AWS, GCP e Azure)

* **AWS (`sa-east-1`, São Paulo):** **ECS Fargate** + **Amazon ECR** + **S3** + **ElastiCache (Redis)** + **RDS (PostgreSQL)** + **ClickHouse Cloud** + **AWS Secrets Manager** + **Amazon Managed Prometheus/Grafana**.
* **GCP (`southamerica-east1`, São Paulo):** **Cloud Run** (`eval-obs-engine` com `--ingress internal` via Direct VPC Egress) + **Artifact Registry** + **GCS** + **Cloud Memorystore** + **Cloud SQL** + **BigQuery** sobre Parquet no GCS.
* **Azure (`brazilsouth`, São Paulo):** **Azure Container Apps (ACA)** com ingress interno na VNet + **ACR** + **ADLS Gen2** + **Azure Cache for Redis** + **Azure Database for PostgreSQL** + **Azure Key Vault**.

---

## 6. Regras de Ouro de Cloud FinOps

1. **Mesma zona de disponibilidade (`São Paulo`):** evita cobrança de tráfego cross-AZ e protege o orçamento de `<= 20 ms` de overhead da plataforma.
2. **Instâncias apenas CPU para `eval-obs-engine`:** `GuardrailsOnnxEngine` (`TF-IDF + LogisticRegression`) e `SemanticCacheSoA` (`Numba`) respondem em `< 5 ms` em CPU — não pague por GPUs.
3. **Priorize `slm_local` e Cache Semântico antes de modelos `frontier`:** preserve o corte de **`63,32%`** no custo por 1k spans obtido na plataforma.
