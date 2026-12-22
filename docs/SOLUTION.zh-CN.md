> **Language / Idioma / 语言:** [English](SOLUTION.md) | [Português (PT-BR)](SOLUTION.pt-BR.md) | **简体中文 (ZH-CN)**

# 解决方案架构（`SOLUTION.md`）— `ds/cases/llmops`

> **Case 02：** 面向虚拟电商与金融科技超级应用 **XYZ**（`refund_support`、`credit_assistant`、`merchant_ops`、`semantic_analytics`）的 LLMOps、持续评估（Evals）、可观测性与护栏平台。

---

## 1. 混合架构概览（TypeScript TOP + Python DOP/DOD）

平台依据两种语言的技术优势拆分职责，并通过 `contracts/` 下共享的 **JSON Schema 契约**（`additionalProperties: false`）连接：

| 层级 | 服务与技术栈 | 范式与核心保证 |
| :--- | :--- | :--- |
| **运行时网关、FinOps、弹性与追踪** | `services/llm-gateway/` (`TypeScript strict: true`, `Bun`, `Zod`, `@ts-model-checker/core`) | **TOP：** 品牌类型、可辨识联合、`Result<T, E>`，针对 `CircuitBreaker`、`TokenBudget` 与 `PromptLifecycle` 的 BFS/Tarjan 状态证明 |
| **持续评估、可观测性与数值内核** | `services/eval-obs-engine/` (`Python 3.10`, `uv`, `Polars`, `DuckDB`, `SciPy`, `ONNX Runtime`, `Numba`) | **DOP：** 纯净的 `domain/` 与 `transformations/`（`import-linter`，零 `pandas`）· **DOD：** L3 驻留 SoA 语义缓存（`12 MiB`）与 ONNX 护栏 `< 20 ms p99` |

---

## 2. 5 大子问题与解决方案映射

1. **静默回归与缺乏评估驱动开发（EDD）：**
   - 版本化黄金测试集（`1,200` 条用例分为 `calibration`/`holdout`）+ 确定性评估器（`eval_metrics.py`）+ 基于 **Cohen's Kappa** 的裁判校准（`judge_calibration.py`）+ 配对 A/B 检验（**McNemar** 与 **Bootstrap**，`ab_stats.py`）+ CI 阻断式 `eval-gate` CLI（`.github/workflows/eval-gate.yml`），并与 `PromptLifecycle` 状态机绑定（`eval-gate-loader.ts`）。
2. **幻觉、提示词注入与 PII 隐私泄露（LGPD）：**
   - 长度受限的 Unicode **NFKC** + `Cf` 格式字符清除 + NFD 去重音折叠 + 数学校验的巴西 PII 脱敏器（模 11 `CPF`、含 `XX.XXX.XXX/XXXX-XX` 的 `CNPJ`、Luhn `PAN`、`Pix` UUID、邮箱、巴西手机号，且对订单号零误报）+ 轻量级 **ONNX Runtime** 分类器（`injection_clf.onnx`，`66 KB`，`zipmap=False`）+ 商业权限校验（`refund_support <= R$ 200`、`credit_assistant`）+ 红队测试（`600` holdout 样本）。
3. **不可预测的多轮对话与工具调用故障：**
   - 兼容 OTel/Langfuse 的 `buildValidatedSpan()`（`parent_span_id`、`tool_calls[]`、`TTFT`/`TPOT`）+ `LocalTraceStore` + **`FailureReplayEngine`**（`failure-replay.ts`），基于录制 Mock 确定性回放失败会话并导出至黄金测试集，配合 Polars/DuckDB `trace_analytics.py`。
4. **成本与延迟失控（Agentic FinOps）：**
   - `ModelRouter` 分级路由（`slm_local`、`mid_tier`、`frontier`）+ `FinOpsBudgetManager` 原子预扣与结算（`remainingTokens >= 0`、`NaN` 防护、按 `leaseId` 幂等）+ **`SemanticCacheSoA`**（`float32[16384, 64]` = `4.25 MiB` L3 驻留，按 `(domain_id, prompt_version, scope_key)` 与 TTL 隔离，Numba 并行余弦检索）。
5. **生产弹性与安全加固：**
   - `ResilienceOrchestrator` 集成**熔断器**（`Closed → Open → HalfOpen`）、多上游 **Fallback 链**、优雅降级及 Structured Outputs `Zod` 校验，并通过 **`@ts-model-checker/core`** 穷举验证。

---

## 3. 已验证的不变量定理（TOP）

* **T1（DOP 纯度）：** `import-linter` 维持 `2/2` 契约，禁止 `domain/` 与 `transformations/` 导入 `effects` 或 `pandas`。
* **T2（Eval Gate）：** `PromptLifecycleEvalGate`（**PASSED**，6 状态）+ `evaluatePrompt()` 阻止未经 `domainId` 匹配的 `EvalGateReport` 晋升至 `Production`。
* **T3（安全与权限）：** `GuardrailsOnnxEngine` + `pii_redactor.py` 证明有效 PII 脱敏率 `100%`、订单号误报率 `0%`（`Hypothesis`）。
* **T4（FinOps 与隔离）：** `FinOpsBudgetCache`（**PASSED**，16 状态）+ `fast-check` 证明 `remainingTokens ∈ [0, dailyLimitTokens]`，且跨域/跨版本/跨租户/过期缓存零命中。
* **T5（弹性）：** `CircuitBreakerFallback`（**PASSED**，13 状态）+ `fast-check` 证明冷却期内 `OPEN` 状态零直发且无死锁终止。

---

## 4. 从 Local-First 演进至云端（`docker-compose.yml`）

POC 在 `~5–7 GiB` 可用内存内 **100% Local-First** 运行（Polars/DuckDB/Parquet `zstd`、JSONL、内存 SoA、CPU ONNX）。云端/预发布环境通过 [docker-compose.yml](../docker-compose.yml) 启动 `Langfuse + ClickHouse + PostgreSQL + Redis + Prometheus + Grafana` 与两个 `@sha256` 锁定的服务镜像（可选 `optional-litellm` profile 启用 `litellm-proxy`）。
