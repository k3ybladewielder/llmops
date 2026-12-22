> **Language / Idioma / 语言:** **English** | [Português (PT-BR)](HOW-SCALE-TO-CLOUD.pt-BR.md) | [简体中文 (ZH-CN)](HOW-SCALE-TO-CLOUD.zh-CN.md)

# How to Scale the POC to the Cloud (AWS, GCP, and Azure)

> This guide was written for readers with no prior cloud infrastructure experience. It shows **how to turn the XYZ LLMOps platform running on your laptop today (`Local-First`) into an enterprise cloud platform**, explaining **which services to use**, **why**, **when to migrate**, and **what changes in code and configuration**.

---

## 1. Overview: From Your Laptop to the Cloud

In the **current POC (`Local-First`)**, everything runs as lightweight local processes on your machine to stay within the `~5.5 GiB` RAM budget in `.docs/MACHINE.md`:
* Local **Parquet (ZSTD)** and **JSONL** files under `.data/` act as the Telemetry Lake (`bronze/`, `silver/`, `gold/`, `golden_sets/`).
* An L3-resident Numba **Structure-of-Arrays** buffer (`SemanticCacheSoA`, `16,384` slots) provides sub-millisecond semantic caching isolated by `(domain_id, prompt_version, scope_key)` and TTL.
* `GuardrailsOnnxEngine` runs local **ONNX Runtime** (`injection_clf.onnx`) + Brazilian PII/LGPD redaction + commercial policy checks on CPU.
* Both the **LLM Gateway (TypeScript / Bun)** and the **Eval & Observability Engine (Python / FastAPI)** run as local processes without containers.

In **Cloud Production**, multiple replicas run concurrently behind a load balancer: in-memory `SemanticCacheSoA` slots, `FinOpsBudgetManager` token leases, and `LocalTraceStore` JSONL files cannot remain local to a single process. That is why [docker-compose.yml](../docker-compose.yml) separates each responsibility into a dedicated component:

```mermaid
flowchart TB
    LB["Load Balancer / API Gateway\n(HTTPS)"] --> GW["LLM Gateway\n(TypeScript / Bun)"]
    GW -->|"Guardrails & Cache\n(X-Internal-Token)"| ENG["Eval & Obs Engine\n(Python + ONNX)"]
    GW <-->|"Distributed FinOps\n& Cache State"| REDIS["Managed Redis"]
    ENG <-->|"injection_clf.onnx\n(Read-Only)"| OBJ["Object Storage\n(S3 / GCS / ADLS)"]
    GW & ENG -->|"OTel Spans\n& Traces"| LF["Langfuse\n(Postgres + ClickHouse)"]
    GW & ENG -->|"Latency & Cost\nMetrics"| OBS["Prometheus\n& Grafana"]
    BATCH["CI/CD Eval Gate\n& Batch Replay"] -->|"Parquet ZSTD"| OBJ
    GW -.->|"Optional Multi-Provider\nProxy (Decision D3)"| LITE["LiteLLM Proxy"]
```

---

## 2. Service Mapping: Local POC vs. Docker Compose vs. AWS, GCP, and Azure

| Platform Role | Local POC (Current) | Docker Compose (Staging) | **AWS** (Amazon) | **GCP** (Google Cloud) | **Azure** (Microsoft) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **1. Telemetry Lake & ONNX Artifacts** | `.data/` (`.parquet`, `.jsonl`, `.onnx`) | Local `:ro` bind mount (`./.data/models_onnx`) | **Amazon S3** | **Google Cloud Storage (GCS)** | **Azure Data Lake Storage (ADLS Gen2)** |
| **2. Distributed Cache & FinOps State** | `SemanticCacheSoA` (RAM) + in-memory `FinOpsBudgetManager` | `redis:7-alpine` (`--requirepass`) | **Amazon ElastiCache for Redis** | **Cloud Memorystore for Redis** | **Azure Cache for Redis** |
| **3. LLM Observability & Prompt Store** | `LocalTraceStore` (`.jsonl`) + DuckDB | `langfuse:3.12.0` + `postgres:16-alpine` + `clickhouse:24.8-alpine` | **Langfuse on ECS/EKS + RDS + ClickHouse Cloud** | **Langfuse on Cloud Run/GKE + Cloud SQL + ClickHouse** | **Langfuse on ACA/AKS + Azure PostgreSQL + ClickHouse** |
| **4. Application Containers (`llm-gateway` + `eval-obs-engine`)** | Local processes (`bun` + `uv`) | Docker services (`non-root`, `@sha256` pinned) | **AWS ECS (Fargate)** or **EKS** | **Google Cloud Run** or **GKE** | **Azure Container Apps** or **AKS** |
| **5. Container Image Registry** | Local build | Local build | **Amazon ECR** | **Artifact Registry** | **Azure Container Registry (ACR)** |
| **6. Metrics & Dashboards (`p99`, Cache Hit, Cost)** | CLI `traces` + DuckDB diagnostics | `prometheus` + `grafana` | **Amazon Managed Prometheus + Grafana** | **Cloud Monitoring + Managed Prometheus** | **Azure Monitor + Managed Grafana** |
| **7. Continuous Evals & Red-Teaming** | `llmops-engine` CLI + GitHub Actions | Scheduled Worker / CI Job | **AWS Batch** / **ECS Scheduled Tasks** | **Cloud Run Jobs** / **Cloud Scheduler** | **Azure Container Apps Jobs** |
| **8. Multi-Provider Upstream Proxy (Optional)** | Direct TS `ProviderAdapter` | `litellm-proxy` (`optional-litellm` profile) | **LiteLLM on ECS** or **Amazon Bedrock Gateway** | **LiteLLM on Cloud Run** or **Vertex AI** | **LiteLLM on ACA** or **Azure AI Foundry** |

---

## 3. What Changes in Code? (DOP Boundary Isolation)

Thanks to the **DOP** (`domain/`, `transformations/`, `effects/`) and **TOP** (`PromptLifecycle`, `FinOpsBudget`, `CircuitBreaker`) separation, **you do NOT rewrite guardrail policies, PII redaction, McNemar/kappa statistics, or prompt-gate invariants when moving to the cloud**. You only swap adapters in `effects/`:

1. **Parquet & Replay Storage (`services/eval-obs-engine/src/llmops_engine/effects/io.py`):**
   * *Today:* `scan_parquet` and `read_text_safe` read local `.data/` files confined by `_validate_path` and `O_NOFOLLOW`.
   * *In the Cloud:* pass cloud object URIs (`s3://...`, `gs://...`, `abfss://...`) backed by IAM workload identities so **Polars** and **DuckDB** query ZSTD Parquet directly from the Data Lake.
2. **Semantic Cache & FinOps Token Leases (`semantic_cache_soa.py` & `finops-budget.ts`):**
   * *Today:* `SemanticCacheSoA` stores hot NumPy arrays in process RAM and `FinOpsBudgetManager` stores `TokenBudgetState` in an in-memory `Map`.
   * *In the Cloud:* back multi-replica lookups and atomic token reservations (`reserveTokens` / `settleTokens`) with **Redis** (`Lua` / `EVALSHA` or `HSET` + `DECRBY`) while keeping the exact same `scope_key`, `domain_id`, `prompt_version`, and `AuthorizedBudgetLease` contracts.
3. **Trace Persistence (`services/llm-gateway/src/effects/trace-store.ts`):**
   * *Today:* `LocalTraceStore` appends `TraceSpan` records to local JSONL.
   * *In the Cloud:* ship spans over OTLP/HTTP to **Langfuse** (backed by managed **PostgreSQL** + **ClickHouse**) and expose Prometheus `/metrics` scrapes for `ttft_ms`, `tpot_ms`, `guardrail_blocked`, and `cost_usd`.
4. **ONNX Guardrail Artifact (`LLMOPS_REQUIRE_ONNX=1`):**
   * *Today / Staging:* [docker-compose.yml](../docker-compose.yml) sets `LLMOPS_REQUIRE_ONNX: "1"` and mounts `./.data/models_onnx:/app/.data/models_onnx:ro`.
   * *In the Cloud:* pull the signed `injection_clf.onnx` artifact from **S3 / GCS / ACR** into a read-only container mount (or bake the vetted `.onnx` file into the immutable `eval-obs-engine` image at build time) so startup remains **fail-closed**.
5. **Secrets & Internal Service Auth:**
   * Never store secrets in code or `.env` files committed to Git. Inject `LLMOPS_INTERNAL_API_TOKEN`, `POSTGRES_PASSWORD`, `CLICKHOUSE_PASSWORD`, `REDIS_PASSWORD`, `NEXTAUTH_SECRET`, and `LANGFUSE_SALT` from **AWS Secrets Manager**, **GCP Secret Manager**, or **Azure Key Vault**.

---

## 4. Generic Step-by-Step (From Zero to Deploy on Any Cloud)

1. **Generate the ONNX guardrail model and test the hardened Compose stack locally (requires `>= 16 GiB` RAM or a staging VM):**
   ```bash
   cd cases/llmops/services/eval-obs-engine
   uv run llmops-engine generate --total-spans 10000
   uv run llmops-engine train-guardrail
   cd ../..
   docker compose up --build
   ```
2. **Provision the managed stateful services in a private VPC/VNet:**
   * Object Storage bucket (`.parquet` lake + `.onnx` artifacts).
   * Managed **PostgreSQL** + **ClickHouse** (for Langfuse traces).
   * Managed **Redis** in the same region/zone as the compute services.
3. **Build and push both `@sha256`-pinned container images:**
   * [services/eval-obs-engine/Dockerfile](../services/eval-obs-engine/Dockerfile) -> `eval-obs-engine` (port `8001`).
   * [services/llm-gateway/Dockerfile](../services/llm-gateway/Dockerfile) -> `llm-gateway` (port `8080`).
4. **Deploy with private service-to-service networking:**
   * Deploy `eval-obs-engine`, `postgres`, `clickhouse`, and `redis` on **private subnets only** (no public IP).
   * Expose only `llm-gateway` (and optionally `grafana` / `langfuse` behind SSO/VPN) via an **HTTPS Load Balancer**.
   * Enforce `LLMOPS_INTERNAL_API_TOKEN` between `llm-gateway` and `eval-obs-engine`, and keep `LLMOPS_REQUIRE_ONNX=1`.
5. **Wire CI/CD Eval Gate + Autoscaling:**
   * Run [.github/workflows/eval-gate.yml](../.github/workflows/eval-gate.yml) on every PR so prompt regressions (`v2_regressed`) are blocked before deployment.
   * Autoscale `llm-gateway` and `eval-obs-engine` on `CPU > 60%` or platform overhead `p99 > 15 ms` (protecting the `<= 20 ms` platform overhead target).

---

## 5. Provider-Specific Guides

### 5.1 Amazon Web Services (AWS)
* **Containers:** Start with **AWS ECS Fargate** (`sa-east-1`, São Paulo) pulling images from **Amazon ECR**. Move to **EKS** only if you already operate a multi-team Kubernetes platform.
* **State & Telemetry:** **Amazon S3** (Parquet + ONNX), **Amazon ElastiCache (Redis)**, **Amazon RDS for PostgreSQL**, and **ClickHouse Cloud** (or self-managed on EKS) for Langfuse.
* **Security & Observability:** Store secrets in **AWS Secrets Manager**; keep `eval-obs-engine` in private subnets behind an internal ALB/Cloud Map; use **Amazon Managed Prometheus + Grafana**.

### 5.2 Google Cloud Platform (GCP)
* **Containers:** **Google Cloud Run** (`southamerica-east1`, São Paulo) with **Artifact Registry**. Expose `llm-gateway` publicly behind Cloud Load Balancing / Cloud Armor and restrict `eval-obs-engine` to internal ingress (`--ingress internal`) via Direct VPC Egress.
* **State & Telemetry:** **Google Cloud Storage (GCS)**, **Cloud Memorystore for Redis**, **Cloud SQL for PostgreSQL**, and **BigQuery** external tables over GCS Parquet for ad-hoc trace analytics.
* **Observability:** **Cloud Monitoring** + **Google Cloud Managed Service for Prometheus**.

### 5.3 Microsoft Azure
* **Containers:** **Azure Container Apps (ACA)** (`brazilsouth`, São Paulo) with **Azure Container Registry (ACR)** and internal-only VNet ingress for `eval-obs-engine`.
* **State & Telemetry:** **ADLS Gen2**, **Azure Cache for Redis**, **Azure Database for PostgreSQL Flexible Server**, and **Azure Key Vault** for all Compose/runtime secrets.
* **Observability:** **Azure Monitor** + **Azure Managed Grafana**.

---

## 6. Cloud Cost Golden Rules (Cloud FinOps)

1. **Co-locate in one availability zone (`São Paulo`):** keeping `llm-gateway`, `eval-obs-engine`, and `Redis` in the same zone eliminates cross-AZ egress charges and preserves the `< 20 ms` platform overhead budget.
2. **Use CPU-only nodes for `eval-obs-engine`:** `GuardrailsOnnxEngine` (`TF-IDF + LogisticRegression` ONNX) and `SemanticCacheSoA` (`Numba` SIMD) run in `< 5 ms` on commodity CPUs — do not provision GPUs for guardrail classification or cache lookups.
3. **Keep `slm_local` / semantic cache in front of `frontier` models:** enforce `FinOpsBudgetManager` domain budgets and semantic cache hits first so expensive `frontier` calls are reserved only for complex multi-turn or `credit_assistant` / `semantic_analytics` queries.
