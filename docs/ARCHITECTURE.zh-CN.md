> **Language / Idioma / 语言:** [English](ARCHITECTURE.md) | [Português (PT-BR)](ARCHITECTURE.pt-BR.md) | **简体中文 (ZH-CN)**

# 平台架构 — `llmops`（从业务到闭环、硬件与核心差异化）

> 本文档从业务域到底层闭环机制、内存布局与安全边界，系统阐述虚拟超级应用 **XYZ**（支付、信贷、商户运营与语义分析）的 **LLMOps、持续评估（Evals）、可观测性与护栏** 平台架构，重点呈现包含故障反馈飞轮在内的四大运行闭环与可量化工程收益。

---

## 第一层 — 业务概览：产品域与 Local-First 规模约束

缺乏治理的大模型上线会导致静默回归、LGPD 隐私泄露、提示词注入与成本失控。本平台在 `.docs/MACHINE.md` 定义的 `<= 5.5 GiB` 内存预算内统一承载 **XYZ 四大核心产品域**：

1. **`refund_support`（`domain_code = 0`）：** 客服与 Pix MED 争议处理，强制 **`<= R$ 200.00`** 自动退款权限上限（`REFUND_ALCADA_EXCEEDED`）。
2. **`credit_assistant`（`domain_code = 1`）：** 授信资格与账单重整助手，严禁未经验证工具授权的额度承诺（`CREDIT_UNAUTHORIZED_PROMISE`）。
3. **`merchant_ops`（`domain_code = 2`）：** 服务 `60 万` PJ 商户的运营与对账助手（默认路由至 `slm_local`）。
4. **`semantic_analytics`（`domain_code = 3`）：** 面向认证业务指标的只读语义查询。

```mermaid
flowchart LR
    DATA[".data/\nParquet + ONNX"] --> PEFF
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

## 第二层 — 混合服务拆分与共享契约

双端通过 [contracts/](../contracts/) 下 4 个严格 JSON Schema（`additionalProperties: false`）交互：[gateway_request.schema.json](../contracts/gateway_request.schema.json)、[guardrail_verdict.schema.json](../contracts/guardrail_verdict.schema.json)、[trace_span.schema.json](../contracts/trace_span.schema.json) 与 [eval_gate_report.schema.json](../contracts/eval_gate_report.schema.json)。

| 服务 | 语言 / 技术栈 | 核心模块 | 架构规范 |
| :--- | :--- | :--- | :--- |
| **`services/llm-gateway`** | **TypeScript** (`strict: true`, Bun, Zod, `@ts-model-checker/core`) | `domain/`、`gateway/`、`observability/`（`tracer.ts`、`failure-replay.ts`）、`effects/`（`trace-store.ts`）、`index.ts` | **TOP：** 品牌类型（`EvalGateEvidence`、`AuthorizedBudgetLease`）在编译期杜绝跳过评估门禁与预算透支。 |
| **`services/eval-obs-engine`** | **Python 3.10** (`uv`, Polars, DuckDB, Numba, SciPy, scikit-learn, ONNX Runtime, FastAPI) | `domain/`、`transformations/`、`engine/`（`guardrails_onnx.py`、`semantic_cache_soa.py`）、`effects/`（`io.py`、`api.py`、`eval_runner_io.py`、`redteam.py`、`cli.py`） | **DOP + DOD：** `import-linter` 维持 `2/2` 契约，禁止 `domain/` 与 `transformations/` 导入 `effects/` 或 `pandas`。 |

---

## 第三层 — 四大核心运行闭环（推理、门禁、熔断与反馈飞轮）

### 闭环 1 — 同步推理、分层护栏、FinOps 与 SoA 语义缓存（`< 20 ms p99`）
每次请求均严格受限于平台开销预算（`TS <= 6 ms` + `IPC <= 3 ms` + `Python <= 11 ms`）：

```mermaid
sequenceDiagram
    autonumber
    participant C as "客户端 / 应用"
    participant GW as "llm-gateway (TS)"
    participant PY as "eval-obs-engine (Py)"
    participant SC as "SemanticCacheSoA (L3)"
    participant PRV as "LLM / Fallback 链"

    C->>GW: POST /v1/prefilter (禁止 system 角色)
    GW->>GW: 全轮次预过滤 (NFKC + Cf + NFD + 巴西千分位金额)
    GW->>GW: ModelRouter + FinOps reserveTokens (防 NaN)
    GW->>PY: POST /guardrails/check (X-Internal-Token)
    PY->>PY: ONNX (Lock) + PII 脱敏 + 商业策略 (approval=False)
    GW->>PY: POST /cache/lookup (domain, prompt, scope_hash, now_ms)
    PY->>SC: Numba 并行余弦检索 (16,384 x 64 float32, RLock)
    alt 缓存命中 (sim >= 0.88 且 TTL 有效)
        SC-->>GW: 直接返回缓存 (外部 LLM 零开销)
    else 缓存未命中
        GW->>PRV: CircuitBreaker + Retry + Tier 上游
        PRV-->>GW: Structured Output (Zod 校验)
        GW->>PY: POST /cache/insert (入出双检护栏后写入)
    end
    GW->>GW: 幂等 settleTokens + 上报 OTel TraceSpan
    GW-->>C: 返回结果
```

### 闭环 2 — 受控提示词生命周期（`PromptLifecycle` + CI/CD Eval Gate）
任何提示词版本必须依次通过校准、确定性指标与配对 McNemar 检验，并获得 `Symbol` 密封令牌（`PROMPT_GATE_BRAND`）方可晋升生产：

```mermaid
stateDiagram-v2
    [*] --> Draft
    Draft --> Evaluated: EvalGateReport (Zod + domainId + kappa >= 0.75)
    Evaluated --> CanaryAB: trafficPercent in (0, 100)
    CanaryAB --> Production: 线上 McNemar 无回归
    Evaluated --> RolledBack: 指标或 McNemar 失败
    CanaryAB --> RolledBack: 检测到线上回归
    Production --> RolledBack: 漂移或生产故障
```

### 闭环 3 — 故障弹性与熔断恢复闭环（`CircuitBreakerFallback`）
经过 `@ts-model-checker/core`（`13` 个可达状态）穷举验证，外部 `429`/`503` 绝不雪崩传播：

```mermaid
stateDiagram-v2
    [*] --> Closed
    Closed --> Open: 连续失败达到阈值
    Open --> HalfOpen: 冷却结束 (期间零直发请求)
    HalfOpen --> Closed: 探测成功
    HalfOpen --> Open: 探测失败 (走 Fallback / 优雅降级)
```

### 闭环 4 — 持续评估与生产故障反馈飞轮（核心差异化）
本平台并非仅在部署前跑一次离线脚本，而是将 **黄金集校准**、**CI 统计阻断**、**线上链路热点诊断** 与 **零外网故障回放** 闭环联动：

```mermaid
flowchart LR
    GS["1. 黄金测试集\ncalibration\nholdout"] --> CAL["2. 裁判校准\nKappa >= 0.75\n人类基准对齐"]
    CAL --> DET["3. 确定性评估\nMcNemar A/B\nJSON 与工具"]
    DET --> CI["4. CI 门禁\nexit 0 vs 2\n拦截回归"]
    CI --> FSM["5. TS 状态机\n品牌令牌门禁\n灰度到生产"]
    FSM --> DIAG["6. 可观测性\n热点诊断\n故障回放"]
    DIAG -->|"沉淀至 Holdout"| GS
```

* **步骤 1–4（`eval_runner_io.py`、`judge_calibration.py`、`eval_metrics.py`、`ab_stats.py`）：** 隔离 `300` 条 `calibration` 与 `900` 条 `holdout` 样本（`0%` 重叠），要求 `Cohen's Kappa >= 0.75` 方可放行自动裁判，结合精确双侧 McNemar 检验与质量门限（`schema >= 0.96`、`hallucination <= 0.02`、`redteam >= 0.95`），若出现回归（`v2_regressed`）CI 返回退出码 `2` 自动拦截。
* **步骤 5（`prompt-lifecycle.ts`、`eval-gate-loader.ts`）：** 严格核对 `domainId` 与 `candidatePromptVersion`，金丝雀阶段回归即刻触发 `rollbackPrompt`。
* **步骤 6（`trace_analytics.py` + `failure-replay.ts`）：** `trace-diagnostics` 自动排序多轮热点，随后 `replayFailedSession()` 离线基于录制 Mock 确定性复现故障，并通过 `exportFailureToGoldenCase()` 直接沉淀为永久 `holdout` 回归样本——彻底消除同类故障二次复发。

---

## 第四层 — 核心工程差异化、收益与量化对比

| 核心差异化 | 工程实现机制 | 实测收益与业务价值 |
| :--- | :--- | :--- |
| **1. TOP + DOP + DOD 三重融合** | TS 品牌类型与 TLA+ + Python 纯 Polars DOP（`import-linter`）+ Numba/ONNX DOD | 编译期拦截非法状态跃迁与预算透支；零 `pandas`，压测峰值仅 **`254.97 MB RSS`**。 |
| **2. 闭环持续评估与零网回放** | `Kappa` 校准 + `McNemar` CI 门禁 + `trace-diagnostics` + `FailureReplayEngine` | 自动拦截 `v2_regressed`（`exit 2`），精准识别多轮热点并自动反哺测试集。 |
| **3. 无 GPU 亚毫秒 ONNX 护栏与精准 LGPD** | `skl2onnx`（`66 KB` + `Lock`）+ `NFKC`/`Cf`/`NFD`/千分位 + 模 11/Luhn 脱敏 | **`0.1653 ms p50` / `0.6516 ms p99`**（较 `20 ms` 快 `30×`），红队 **`100%`** 拦截，订单号 **`0%`** 误报。 |
| **4. L3 驻留 SoA 语义缓存** | 紧凑 `float32[16384, 64]` + `blake2b` `scope_hashes`、`RLock`、ID 回收与 Numba 12 线程 | 热点仅 **`4.2500 MiB`** 驻留 `12 MiB` L3，检索 **`4.68 ms p50`**，跨域/过期零泄露。 |
| **5. TLA+ 形式化证明与 FinOps 降本** | `@ts-model-checker/core` 状态证明 + `slm_local` 分级路由 + 幂等防 `NaN` 租约 | 三项状态机证明全部 **PASSED**，每千次调用成本锐减 **`63.32%`**（`$4.59 → $1.68 / 1k`）。 |
| **6. 四轮全量对抗安全审计** | `/security-audit` `run-1` → `run-4`（PR #8 与 PR #9） | 修复 `29` 个风险点（`O_NOFOLLOW`、fail-closed 鉴权、HTTP 超时、`@sha256`、`LLMOPS_REQUIRE_ONNX=1`），**0 漏洞残留**。 |

---

## 第五层 — 安全隔离与供应链防护
* **文件系统隔离（`effects/io.py`）：** 统一 `O_NOFOLLOW`、`base_dir` 限制、禁止符号链接、原子 `os.replace` 及 DuckDB `enable_external_access=false`。
* **容器与 CI 供应链：** 非 root Dockerfile（`appuser`/`bun`）、全量 `@sha256` 镜像摘要、`:ro` ONNX 挂载强制 `LLMOPS_REQUIRE_ONNX=1`、ClickHouse/Redis/Postgres 密码认证及 `contents: read` + 40 位 SHA 锁定的 CI 工作流。
