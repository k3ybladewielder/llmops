> **Language / Idioma / 语言:** [English](ARCHITECTURE.md) | [Português (PT-BR)](ARCHITECTURE.pt-BR.md) | **简体中文 (ZH-CN)**

# 平台架构 — `llmops`（从业务到硬件）

> 本文档从业务域到底层内存布局、契约与安全边界，全面介绍虚拟超级应用 **XYZ**（支付、信贷、商户运营与语义分析）的 **LLMOps、持续评估（Evals）、可观测性与护栏（Guardrails）** 平台架构。

---

## 第一层 — 业务概览：平台定位与服务对象

在金融和零售场景中缺乏治理地运行大模型会导致三类问题：静默的提示词回归（*Schema Drift* 或策略幻觉）、LGPD/PII 隐私泄露与提示词注入攻击，以及 *frontier* 模型成本失控。

`llmops` 平台采用 **Local-First** 架构（内存上限 `<= 5.5 GiB`，见 `.docs/MACHINE.md`），统一承载 **四个业务域**：

1. **`refund_support`（`domain_code = 0`）：** 客服、取消订单、退款与 MED 争议处理，强制执行 **`<= R$ 200.00`** 自动退款限额（`REFUND_ALCADA_EXCEEDED`）。
2. **`credit_assistant`（`domain_code = 1`）：** 授信资格、额度与账单重整助手，拦截未经工具验证的授信承诺（`CREDIT_UNAUTHORIZED_PROMISE`）。
3. **`merchant_ops`（`domain_code = 2`）：** PJ 商户运营与结算对账助手（默认路由至 `slm_local`）。
4. **`semantic_analytics`（`domain_code = 3`）：** 基于认证业务指标的只读语义查询（`query_semantic_metric`、`list_certified_metrics`）。

```mermaid
flowchart LR
    DATA[".data/\nParquet + ONNX"] --> PY
    subgraph PY["eval-obs-engine (Python DOP + DOD)"]
        direction TB
        PDOM["domain/\nResult + PII + 策略"] --> PTRANS["transformations/\n评估 + A/B + 链路"] --> PEFF["effects/\nio.py + api.py + cli.py"]
        PDOM --> PENG["engine/\nONNX + SoA 缓存 L3"] --> PEFF
    end
    CONTRACTS["contracts/\n4 JSON Schemas"] <--> PEFF
    CONTRACTS <--> TEFF
    subgraph TS["llm-gateway (TypeScript TOP)"]
        direction TB
        TDOM["domain/\nFSM + FinOps + CB"] --> TGW["gateway/\n预过滤 + 路由 + 回放"] --> TEFF["effects/\ntrace-store + index.ts"]
    end
    TLA["models/\nTLA+ 证明"] -.->|"验证"| TDOM
    INFRA["docker-compose.yml\nLangfuse + ClickHouse + Redis"] -.->|"Cloud / Staging"| PEFF
    INFRA -.-> TEFF
```

---

## 第二层 — 混合服务拆分（TypeScript `llm-gateway` + Python `eval-obs-engine`）

两个服务通过 [contracts/](../contracts/) 下 4 个严格的 JSON Schema（`additionalProperties: false`）通信：
* [gateway_request.schema.json](../contracts/gateway_request.schema.json)
* [guardrail_verdict.schema.json](../contracts/guardrail_verdict.schema.json)
* [trace_span.schema.json](../contracts/trace_span.schema.json)
* [eval_gate_report.schema.json](../contracts/eval_gate_report.schema.json)

| 服务 | 语言 / 技术栈 | 核心职责 | 架构约束 |
| :--- | :--- | :--- | :--- |
| **`services/llm-gateway`** | **TypeScript** (`strict: true`, Bun, Zod, `@ts-model-checker/core`) | HTTP 入口（`src/index.ts`）、快速预过滤（`guardrail-prefilter.ts`）、`PromptLifecycle` 状态机、`FinOpsBudgetManager`、`CircuitBreaker`、`ModelRouter`、OTel 追踪与回放。 | **面向定理编程（TOP）：** 品牌类型（`EvalGateEvidence`、`AuthorizedBudgetLease`）在编译期杜绝跳过评估门禁或预算透支。 |
| **`services/eval-obs-engine`** | **Python 3.10** (`uv`, Polars, DuckDB, Numba, SciPy, scikit-learn, ONNX Runtime, FastAPI) | 90 天合成遥测生成（`400k` spans）、`Bronze → Silver` Parquet ZSTD 流水线、评估门禁（`Cohen's Kappa` + `McNemar`）、ONNX 护栏与 PII 脱敏、`SemanticCacheSoA` 与多轮链路分析。 | **面向数据编程（DOP）与 DOD：** `import-linter` 强制隔离 `domain/` 与 `transformations/`，禁止导入 `effects/` 或 `pandas`。 |

---

## 第三层 — 核心流程（状态机、护栏、缓存与回放）

### 3.1 CI/CD 提示词生命周期（`PromptLifecycle` FSM）
所有提示词必须通过 `eval-gate` 统计与安全门禁，并在 [prompt-lifecycle.ts](../services/llm-gateway/src/domain/prompt-lifecycle.ts) 中验证 `domain_id` 与 `candidate_prompt_version` 一致后方可上线：

```mermaid
stateDiagram-v2
    [*] --> Draft
    Draft --> Evaluated: EvalGateReport (kappa >= 0.75, schema >= 0.96, hallucination <= 0.02, redteam >= 0.95)
    Evaluated --> CanaryAB: trafficPercent in [1..50]
    CanaryAB --> Production: 线上 McNemar 无回归
    Evaluated --> RolledBack: 回归拦截
    CanaryAB --> RolledBack: 检测到线上回归
    Production --> RolledBack: 漂移 / 故障
```

### 3.2 分层护栏与 `<= 20 ms p99` 平台开销预算
1. **TypeScript 预过滤器（`guardrail-prefilter.ts`）：** 截断至 `16,384` 字符，执行 `NFKC` + 清除格式字符（`\p{Cf}`）+ NFD 去重音符号（`\p{Mn}`），支持巴西千分位金额解析（如 `R$ 1.500,00`），并对多轮对话中的**所有**消息进行检查。
2. **Python ONNX + PII 服务（`effects/api.py`, `engine/guardrails_onnx.py`）：** 通过 `X-Internal-Token`（`hmac.compare_digest`，未配置时默认 `503` fail-closed）鉴权，使用 `threading.Lock` 保护 ONNX 推理（`injection_clf.onnx`，`66 KB`），脱敏 CPF、CNPJ（含 `XX.XXX.XXX/XXXX-XX`）、Luhn PAN、Pix UUID、邮箱与巴西手机号（保留 11 位非 CPF 订单号），并在服务端强制 `has_verified_tool_approval=False`。
3. **L3 驻留语义缓存（`engine/semantic_cache_soa.py`）：** 将 `16,384 × 64` `float32` 向量与 `domain_codes`、`prompt_ids`、`scope_hashes`（`blake2b`）、`expires_at_ms`（服务端时钟）存放在连续 NumPy 数组中（热点占用 **`4.25 MiB`**，驻留 `12 MiB` L3 缓存），由 `threading.RLock` 保护并按 `(domain_id, prompt_version, scope_key, TTL)` 严格隔离。

### 3.3 多轮链路诊断与确定性故障回放
* **Python（`transformations/trace_analytics.py`）：** 按 `(domain_id, prompt_version, turn_idx)` 聚合 `silver/traces.parquet`，定位多轮故障热点（`refund_support` + `v2_regressed` 第 `2..5` 轮）。
* **TypeScript（`effects/trace-store.ts`, `observability/failure-replay.ts`）：** 使用 `Zod` 校验 `RecordedSession`，离线基于录制的工具 Mock 确定性回放失败会话并导出至 `holdout` 黄金测试集。

---

## 第四层 — 安全加固摘要
* **路径与符号链接隔离（`effects/io.py`）：** `read_text_safe`、`write_text_safe`、`write_bytes_safe` 和 `scan_parquet` 强制使用 `O_NOFOLLOW`、`base_dir` 目录限制、原子 `os.replace` 及 DuckDB `enable_external_access=false`。
* **容器与 CI 供应链：** Dockerfile 使用非 root 用户（`appuser` / `bun`），所有镜像固定 `@sha256` 摘要，`eval-obs-engine` 启用 `LLMOPS_REQUIRE_ONNX=1` fail-closed 启动，ClickHouse/Redis/Postgres 强制认证，CI 工作流配置最小权限 `contents: read` 与 40 位 SHA 锁定。
