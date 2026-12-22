> **Language / Idioma / 语言:** [English](HOW-SCALE-TO-CLOUD.md) | [Português (PT-BR)](HOW-SCALE-TO-CLOUD.pt-BR.md) | **简体中文 (ZH-CN)**

# 如何将 POC 扩展至云端（AWS、GCP 与 Azure）

> 本文档面向无云基础设施前置经验的读者，说明**如何将当前在笔记本电脑上运行的 `Local-First` 平台演进为企业级云平台**，涵盖**服务选型**、**迁移原因**以及**代码与配置的精确变更点**。

---

## 1. 概览：从本地笔记本到云端生产

在**当前 POC（`Local-First`）**中，所有组件均以轻量本地进程运行，内存控制在 `.docs/MACHINE.md` 规定的 `~5.5 GiB` 预算内：
* `.data/` 下的本地 **Parquet (ZSTD)** 与 **JSONL** 文件充当遥测数据湖（`bronze/`、`silver/`、`gold/`、`golden_sets/`）。
* L3 驻留的 Numba **SoA** 缓存（`SemanticCacheSoA`，`16,384` 槽位）按 `(domain_id, prompt_version, scope_key)` 与 TTL 隔离提供亚毫秒级语义缓存。
* `GuardrailsOnnxEngine` 在 CPU 上运行本地 **ONNX Runtime**（`injection_clf.onnx`）、巴西 PII/LGPD 脱敏与商业策略校验。
* **LLM Gateway（TypeScript / Bun）** 与 **Eval & Observability Engine（Python / FastAPI）** 均以无容器本地进程运行。

在**云端生产环境**中，负载均衡器后方会并发运行多个副本：内存中的 `SemanticCacheSoA`、`FinOpsBudgetManager` 租约与 `LocalTraceStore` JSONL 必须外部化。因此 [docker-compose.yml](../docker-compose.yml) 将各职责拆分为独立组件：

```mermaid
flowchart TB
    LB["Load Balancer / API Gateway\n(HTTPS)"] --> GW["LLM Gateway\n(TypeScript / Bun)"]
    GW -->|"护栏与缓存\n(X-Internal-Token)"| ENG["Eval & Obs Engine\n(Python + ONNX)"]
    GW <-->|"分布式 FinOps\n与缓存状态"| REDIS["托管 Redis"]
    ENG <-->|"injection_clf.onnx\n(只读)"| OBJ["对象存储\n(S3 / GCS / ADLS)"]
    GW & ENG -->|"OTel Spans\n与链路追踪"| LF["Langfuse\n(Postgres + ClickHouse)"]
    GW & ENG -->|"延迟与成本\n指标"| OBS["Prometheus\n& Grafana"]
    BATCH["CI/CD Eval Gate\n与批量回放"] -->|"Parquet ZSTD"| OBJ
    GW -.->|"可选多模型代理\n(决策 D3)"| LITE["LiteLLM Proxy"]
```

---

## 2. 服务映射：本地 POC vs. Docker Compose vs. AWS / GCP / Azure

| 平台角色 | 本地 POC（当前） | Docker Compose（预发布） | **AWS** | **GCP** | **Azure** |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **1. 数据湖与 ONNX 模型产物** | `.data/` (`.parquet`, `.jsonl`, `.onnx`) | 只读挂载 (`./.data/models_onnx:ro`) | **Amazon S3** | **Google Cloud Storage (GCS)** | **Azure Data Lake Storage (ADLS Gen2)** |
| **2. 分布式缓存与 FinOps 状态** | `SemanticCacheSoA` (RAM) + 内存 `FinOpsBudgetManager` | `redis:7-alpine` (`--requirepass`) | **Amazon ElastiCache for Redis** | **Cloud Memorystore for Redis** | **Azure Cache for Redis** |
| **3. LLM 可观测性与提示词库** | `LocalTraceStore` (`.jsonl`) + DuckDB | `langfuse:3.12.0` + `postgres:16-alpine` + `clickhouse:24.8-alpine` | **ECS/EKS 上的 Langfuse + RDS + ClickHouse Cloud** | **Cloud Run/GKE 上的 Langfuse + Cloud SQL + ClickHouse** | **ACA/AKS 上的 Langfuse + Azure PostgreSQL + ClickHouse** |
| **4. 应用容器（`llm-gateway` + `eval-obs-engine`）** | 本地进程 (`bun` + `uv`) | Docker 服务（非 root，`@sha256` 锁定） | **AWS ECS (Fargate)** 或 **EKS** | **Google Cloud Run** 或 **GKE** | **Azure Container Apps** 或 **AKS** |
| **5. 容器镜像仓库** | 本地构建 | 本地构建 | **Amazon ECR** | **Artifact Registry** | **Azure Container Registry (ACR)** |
| **6. 指标与监控面板** | CLI `traces` + DuckDB | `prometheus` + `grafana` | **Amazon Managed Prometheus + Grafana** | **Cloud Monitoring + Managed Prometheus** | **Azure Monitor + Managed Grafana** |
| **7. 持续评估与红队测试** | `llmops-engine` CLI + GitHub Actions | 定时 Worker / CI 任务 | **AWS Batch** / **ECS Scheduled Tasks** | **Cloud Run Jobs** / **Cloud Scheduler** | **Azure Container Apps Jobs** |
| **8. 多模型上游代理（可选）** | TS `ProviderAdapter` 直连 | `litellm-proxy` (`optional-litellm` profile) | **ECS 上的 LiteLLM** 或 **Amazon Bedrock Gateway** | **Cloud Run 上的 LiteLLM** 或 **Vertex AI** | **ACA 上的 LiteLLM** 或 **Azure AI Foundry** |

---

## 3. 代码变更点（DOP 边界隔离）

得益于 **DOP**（`domain/`、`transformations/`、`effects/`）与 **TOP**（`PromptLifecycle`、`FinOpsBudget`、`CircuitBreaker`）的严格分层，**上云时无需修改任何护栏规则、PII 脱敏逻辑、McNemar/Kappa 统计或提示词门禁不变量**，仅替换 `effects/` 适配层：

1. **Parquet 与回放存储（`services/eval-obs-engine/src/llmops_engine/effects/io.py`）：**
   * *当前：* `scan_parquet` 与 `read_text_safe` 读取本地 `.data/` 目录。
   * *云端：* 传入 `s3://...`、`gs://...` 或 `abfss://...` 对象存储 URI，结合 IAM 角色由 **Polars** 和 **DuckDB** 直接读写 ZSTD Parquet。
2. **语义缓存与 FinOps 租约（`semantic_cache_soa.py` & `finops-budget.ts`）：**
   * *当前：* 内存 NumPy 数组与内存 `Map`。
   * *云端：* 使用 **Redis** 原子操作（`Lua` / `HSET` + `DECRBY`）支撑多副本共享状态，保持 `scope_key`、`domain_id`、`prompt_version` 与 `AuthorizedBudgetLease` 契约不变。
3. **链路追踪持久化（`services/llm-gateway/src/effects/trace-store.ts`）：**
   * *当前：* `LocalTraceStore` 写入本地 JSONL。
   * *云端：* 通过 OTLP/HTTP 上报至 **Langfuse**（**PostgreSQL** + **ClickHouse**），并向 **Prometheus** 暴露指标。
4. **ONNX 模型产物（`LLMOPS_REQUIRE_ONNX=1`）：**
   * *当前 / 预发布：* [docker-compose.yml](../docker-compose.yml) 强制 `LLMOPS_REQUIRE_ONNX: "1"` 并以 `:ro` 只读挂载 `./.data/models_onnx`。
   * *云端：* 从 **S3 / GCS / ACR** 拉取签名后的 `injection_clf.onnx` 至只读卷或打入不可变镜像，保持 **fail-closed** 启动。
5. **密钥与内部服务鉴权：**
   * 通过 **AWS Secrets Manager**、**GCP Secret Manager** 或 **Azure Key Vault** 注入 `LLMOPS_INTERNAL_API_TOKEN`、`POSTGRES_PASSWORD`、`CLICKHOUSE_PASSWORD`、`REDIS_PASSWORD`、`NEXTAUTH_SECRET` 与 `LANGFUSE_SALT`。

---

## 4. 通用云端部署步骤

1. **生成 ONNX 护栏模型并本地验证 Compose 栈（建议 `>= 16 GiB` 内存或 Staging 虚拟机）：**
   ```bash
   cd cases/llmops/services/eval-obs-engine
   uv run llmops-engine generate --total-spans 10000
   uv run llmops-engine train-guardrail
   cd ../..
   docker compose up --build
   ```
2. **在私有子网中创建托管有状态服务：** 对象存储桶、**PostgreSQL**、**ClickHouse** 与同可用区 **Redis**。
3. **构建并推送两个 `@sha256` 锁定的镜像：** [eval-obs-engine/Dockerfile](../services/eval-obs-engine/Dockerfile)（`8001`）与 [llm-gateway/Dockerfile](../services/llm-gateway/Dockerfile)（`8080`）。
4. **配置私有网络部署：** 将 `eval-obs-engine`、`postgres`、`clickhouse`、`redis` 置于私有子网，仅通过 HTTPS Load Balancer 暴露 `llm-gateway`，强制启用 `LLMOPS_INTERNAL_API_TOKEN` 与 `LLMOPS_REQUIRE_ONNX=1`。
5. **启用 CI/CD Eval Gate 与弹性伸缩：** 通过 [.github/workflows/eval-gate.yml](../.github/workflows/eval-gate.yml) 拦截提示词回归，并按 `CPU > 60%` 或平台开销 `p99 > 15 ms` 配置自动扩缩容。

---

## 5. 各云厂商推荐方案

* **AWS（`sa-east-1` 圣保罗）：** **ECS Fargate** + **Amazon ECR** + **S3** + **ElastiCache (Redis)** + **RDS (PostgreSQL)** + **ClickHouse Cloud** + **AWS Secrets Manager**。
* **GCP（`southamerica-east1` 圣保罗）：** **Cloud Run**（`eval-obs-engine` 配置 `--ingress internal`）+ **Artifact Registry** + **GCS** + **Cloud Memorystore** + **Cloud SQL** + **BigQuery**。
* **Azure（`brazilsouth` 圣保罗）：** **Azure Container Apps (ACA)**（内部 VNet 入口）+ **ACR** + **ADLS Gen2** + **Azure Cache for Redis** + **Azure PostgreSQL** + **Azure Key Vault**。

---

## 6. 云端成本黄金法则（Cloud FinOps）

1. **同区同可用区部署：** `llm-gateway`、`eval-obs-engine` 与 `Redis` 置于同一可用区，避免跨区流量费并守住 `<= 20 ms` 平台开销预算。
2. **`eval-obs-engine` 仅使用 CPU 实例：** `GuardrailsOnnxEngine`（TF-IDF + 逻辑回归）与 `SemanticCacheSoA`（Numba）在 CPU 上耗时 `< 5 ms`，无需为护栏和缓存购买 GPU。
3. **优先命中 `slm_local` 与语义缓存：** 在调用 `frontier` 大模型前先走领域预算控制与语义缓存，保持平台上实测的 **`63.32%`** 成本降幅。
