> **Language / Idioma / 语言:** [English](README.md) | [Português (PT-BR)](README.pt-BR.md) | **简体中文 (ZH-CN)**

# XYZ LLMOps — 持续评估（Evals）、可观测性与护栏平台

面向虚拟超级应用 **XYZ**（巴西电商平台与数字银行/金融科技）的企业级 **LLMOps、持续评估、多轮可观测性、亚 20 ms 护栏（Guardrails）、Agentic FinOps 与生产弹性平台**。采用 **TypeScript（`strict: true`, TOP + `@ts-model-checker/core`）** 与 **Python（`Polars` DOP + `ONNX Runtime`/`Numba` DOD）** 混合架构，坚持 **Local-First** 构建，并支持平滑扩展至 **AWS、GCP 与 Azure**。

---

## 1. 业务问题

基于对 **464 家企业** **856 份工程职位**的实证分析，**LLMOps、Evals、可观测性与护栏**在总体需求榜上并列第一（**157 个职位 / 18.3%**，跨 **115 家企业**）。具体映射到 **XYZ**（**2 亿次 LLM 交互/月**、**6,500 万用户**、**60 万 PJ 商户**、**2,000 座城市**），缺乏治理的大模型落地暴露了 **五大核心痛点**：

1. **静默回归与缺乏评估驱动开发：** 团队修改提示词或切换模型时缺少版本化 *Golden Sets*、人类校准的 *LLM-as-a-Judge*（**Cohen's Kappa**）、成对统计 A/B 检验与 CI/CD 阻断门禁。
2. **幻觉、提示词注入与 PII 泄露（LGPD）：** 接入业务 API 的智能体面临 Unicode/NFKC 混淆注入、未经授权的商业承诺（退款 `> R$ 200.00` 或担保授信），以及巴西 PII（`CPF`、`CNPJ`、`Pix`、`PAN`、邮箱、手机号）明文外泄。
3. **不可复现的多轮对话与工具调用故障：** 长对话工具链出现间歇性错误时，因缺少端到端链路追踪（`TTFT`/`TPOT`、`tool_calls[]`）与离线确定性回放引擎，无法快速复现与定位。
4. **FinOps 成本与延迟失控：** 重复简单的商户咨询直连昂贵的 *frontier* 模型，缺少分级路由、原子预算与语义缓存，严重推高千次请求成本。
5. **生产弹性与边界安全缺失：** 缺乏熔断器、多上游降级链、严格契约校验与对抗审计，使系统容易受上游 `429`/`503` 或并发/路径绕过攻击影响。

---

## 2. 解决方案概览

平台在严格契约（`contracts/*.schema.json`）下拆分职责，覆盖 XYZ 四大业务域（`refund_support`、`credit_assistant`、`merchant_ops`、`semantic_analytics`）：

* **LLM 网关（`services/llm-gateway/` — TypeScript `strict: true`, TOP）：** 在编译期与运行时强制执行 `PromptLifecycle` 状态机（`EvalGateEvidence`）、原子 `FinOpsBudgetManager`（防 `NaN` 与防重复结算）、`CircuitBreakerFallback`、`NFKC` + `\p{Cf}` + `NFD` 预过滤、`ModelRouter` 分级路由（`slm_local` / `mid_tier` / `frontier`）、OTel/JSONL 追踪、`FailureReplayEngine` 离线回放及 `@ts-model-checker/core` TLA+ 证明。
* **评估与可观测性引擎（`services/eval-obs-engine/` — Python 3.10, DOP + DOD）：** 基于 Polars + DuckDB + Parquet（`zstd`）生成高保真 **40 万 spans / 90 天**遥测与零重叠黄金测试集（含 `O_NOFOLLOW` 路径隔离）；提供 `Cohen's Kappa` + `McNemar` `eval-gate`；运行线程安全的 **ONNX Runtime** 护栏（`66 KB`，`0.6516 ms p99`）与巴西 PII 脱敏（订单号零误报）；通过 **L3 驻留 Numba SoA 缓存**（`4.25 MiB`）实现严格作用域与 TTL 隔离的语义缓存。

---

## 3. 各主题详细文档导航

### 3.1 平台架构蓝图（从业务域到 L3 缓存）
四层架构拆解，涵盖四大业务域、TS/Python 混合边界、4 个 JSON Schema 契约、`PromptLifecycle` 状态机、分层护栏与安全控制。  

```mermaid
flowchart LR
    CLIENT["客户端 / 应用"] -->|"GatewayRequest"| GW["services/llm-gateway\n(TS strict · TOP + TLA+)"]
    GW -->|"预过滤 + FinOps\n+ 熔断器 + 回放"| CONTRACTS["contracts/*.schema.json\n(4 个严格 JSON Schema)"]
    CONTRACTS <-->|"FastAPI + X-Internal-Token"| PY["services/eval-obs-engine\n(Python 3.10 · DOP + DOD)"]
    PY -->|"ONNX 护栏\n(0.65 ms p99)"| CACHE["SemanticCacheSoA\n(4.25 MiB L3 · Numba)"]
    PY <-->|"Polars / DuckDB\n(O_NOFOLLOW)"| DATA[".data/\nParquet ZSTD, 黄金集与 ONNX"]
    GW -.->|"云端 / 预发布"| CLOUD["docker-compose.yml\nLangfuse, ClickHouse, Postgres, Redis, Grafana"]
```

**查看详情：** **[ARCHITECTURE.zh-CN.md](ARCHITECTURE.zh-CN.md)**

### 3.2 解决方案设计、定理与架构权衡
将 5 大业务痛点映射至具体工程决策，汇总 5 条 TOP 不变量定理（`T1–T5`），并说明零 `pandas` Local-First POC 设计及 Cloud/Staging 蓝图 [docker-compose.yml](../docker-compose.yml)。  
**查看详情：** **[SOLUTION.zh-CN.md](SOLUTION.zh-CN.md)**

### 3.3 汇总结果与性能基准
覆盖第 0 至第 6 阶段的实测数据（`Kappa = 0.823009`、`v2_optimized 95.0%` vs `v2_regressed 83.33%`、红队拦截 `100%`、ONNX `0.6516 ms p99`、SoA 缓存 `4.25 MiB`、FinOps 降本 `-63.32%`、峰值 RSS `254.97 MB`）及 TLA+ 证明结果。  
**查看详情：** **[RESULTS.zh-CN.md](RESULTS.zh-CN.md)**

### 3.4 分步测试指南
从零生成 90 天合成数据、训练 ONNX 分类器、运行 `redteam` / `eval-gate` / `trace-diagnostics`、执行 Python 与 TypeScript 质量安全门禁及 `bench_engine.py` 的完整步骤。  
**查看详情：** **[HOW-TO-TEST.zh-CN.md](HOW-TO-TEST.zh-CN.md)**

### 3.5 测试目录、质量指标与安全审计
汇总 `26` 个 Python 测试（`87.96%` 覆盖率）与 `12` 个 TypeScript 测试、静态分析门禁（`ruff C901<=10`、`mypy --strict`、`import-linter`、`bandit`、`vulture`）、TLA+ 验证及 `run-1` → `run-4` 全量安全审计（`0` 已确认漏洞）。  
**查看详情：** **[QUALITY-TESTS.zh-CN.md](QUALITY-TESTS.zh-CN.md)**

### 3.6 云端扩展指南（AWS、GCP 与 Azure）
说明如何仅替换 `effects/` 适配层即可迁移至云端（`S3`/`GCS`/`ADLS`、托管 `Redis`、基于 `Postgres` + `ClickHouse` 的 `Langfuse`、`Prometheus`/`Grafana`、可选 `litellm-proxy`、`@sha256` 锁定镜像与 fail-closed `LLMOPS_REQUIRE_ONNX=1`），以及 [.github/workflows/eval-gate.yml](../.github/workflows/eval-gate.yml) 自动化流程。  
**查看详情：** **[HOW-SCALE-TO-CLOUD.zh-CN.md](HOW-SCALE-TO-CLOUD.zh-CN.md)**

---

## 4. Local-First 快速启动（无 GPU / 零付费 API）

### 1. Python (`services/eval-obs-engine/`)
```bash
cd services/eval-obs-engine
uv sync --all-groups

# 生成 40 万 spans（90 天）、黄金测试集与对抗样本库
uv run llmops-engine generate --total-spans 400000
uv run llmops-engine silver

# 训练 ONNX 提示词注入分类器并运行红队测试（600 用例）
uv run llmops-engine train-guardrail
uv run llmops-engine redteam

# 运行 CI/CD Eval Gate（v2_optimized 通过；v2_regressed 返回退出码 2 被拦截）
uv run llmops-engine eval-gate --baseline v1_baseline --candidate v2_optimized
uv run llmops-engine trace-diagnostics --min-spans 200

# 性能基准测试（ONNX 护栏、L3 SoA 语义缓存、FinOps）与质量门禁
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

### 3. 云端 / 预发布栈 (`docker-compose.yml`)
```bash
docker compose up -d
# 可选（决策 D3）：启用 LiteLLM Proxy 作为上游多模型聚合网关
docker compose --profile optional-litellm up -d
```
