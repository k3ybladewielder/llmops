> **Language / Idioma / 语言:** [English](SOLUTION.md) | [Português (PT-BR)](SOLUTION.pt-BR.md) | **简体中文 (ZH-CN)**

# 解决方案架构（`SOLUTION.md`）— `ds/cases/llmops`

> **Case 02：** 面向虚拟巴西电商与数字银行超级应用 **XYZ**（`refund_support`、`credit_assistant`、`merchant_ops`、`semantic_analytics`）的 LLMOps、持续评估、可观测性与护栏平台。

---

## 1. 业务问题全景

### 1.1 实证调研与 **XYZ** 企业背景
在编码前对 **464 家企业** 的 **856 份工程职位描述**（`14` 个行业）进行的分析显示，**LLMOps、持续评估（Evals）、可观测性与护栏（`LLMOPS_EVALS_GUARDRAILS`）** 并列总体需求第 1 位：跨 **115 家独立企业** 共 **157 个职位（18.3%）**（`143` 个 AI 工程师岗、`9` 个混合岗、`3` 个 DS、`2` 个其他）。剔除外包后，需求最迫切的产品行业为 **金融与 Fintech（#1，15 岗）**、**教育与企业级 SaaS（#2，13 岗）** 和 **零售与交易平台（#3，8 岗）**。

虚拟企业 **XYZ** 将这些行业需求具象为全国超大规模超级应用：
* **每月 2 亿次 LLM 交互**，服务 **6,500 万终端用户**、**60 万合作商户** 与 **2,000 座巴西城市**；
* **核心成熟度瓶颈：** 搭建演示机器人只需一下午，但在 `2 亿/月` 规模下缺乏评估驱动开发、亚 20 ms 护栏、多轮追踪、FinOps 与生产弹性时，会出现**静默质量滑坡、越权商业承诺、LGPD 隐私泄露、高 MTTR 及前沿模型费用失控**。

### 1.2 硬件约束与本地保真设计（Local-First POC）
全部开发与基准测试均在无独立 GPU 的普通开发笔记本完成（[MACHINE.md](../.docs/MACHINE.md)：`Intel Core i5-1235U`、`12` 线程、`12 MiB` L3 缓存、**`~5–7 GiB` 可用内存**）。通过**保真统计降尺度**，平台在 **400,000 条 spans / 90 天** 遥测上严格复用生产级 JSON Schema、ZSTD Parquet、L3 SoA 缓存布局与 ONNX 图，全程禁用 `pandas`。

---

## 2. 子问题拆解与工程解决方案

### 子问题 1：静默提示词回归与缺乏评估驱动开发（EDD）
* **问题：** 团队修改系统提示词或切换模型时缺少版本化 *Golden Sets*、校准后的 *LLM-as-a-Judge* 与 CI/CD 统计门禁，导致 JSON Schema 破损或业务规则准确率下降数天后才被客诉暴露。
* **解决方案：**
  * 无重叠版本化黄金测试集（`golden_eval_v1.jsonl` 严格切分为 `300 calibration` + `900 holdout`）。
  * 基于 **Cohen's Kappa** 的人类对齐裁判校准（`judge_calibration.py`，要求 `kappa >= 0.75`）与确定性指标（`eval_metrics.py`：JSON 遵循度、工具调用 F1、金额忠实度）。
  * 配对双侧 **McNemar 检验** + **Bootstrap CI**（`ab_stats.py`）接入 `llmops-engine eval-gate`、[.github/workflows/eval-gate.yml](../.github/workflows/eval-gate.yml) 与 TS `PromptLifecycle` 状态机（`Symbol` 品牌类型 `EvalGateEvidence`）。
* **实测结果：** `Kappa = 0.823009`（`>= 0.75`）；**`v2_optimized`**（`95.0%` vs `88.56%`, `p = 0.0`, `schema = 98.33%`, 幻觉 `0.0`）通过放行（退出码 `0`），**`v2_regressed`**（`83.33%`, `p = 6.4e-05`, 幻觉 `16.67%`）自动拦截（退出码 `2`）。

### 子问题 2：幻觉、提示词注入与 PII 泄露（LGPD）
* **问题：** 工具智能体面临 Unicode/NFKC 混淆注入、重音葡语绕过、越权承诺（如未经授权批准 **R$ 850.00** 退款或担保授信）以及 **CPF、CNPJ、Pix 密钥、PAN 卡号、邮箱、手机号** 泄露风险，同时粗糙正则会误杀 11 位订单号。
* **解决方案：**
  * **TypeScript 快速预过滤（`guardrail-prefilter.ts` + `index.ts`）：** 截断至 `16,384` 字符，执行 `NFKC` + `\p{Cf}` 清除 + NFD 去重音折叠，精确解析巴西千分位金额（`R$ 1.500,00`），检查全部多轮消息并执行领域限额。
  * **Python ONNX + PII 引擎（`guardrails_onnx.py`、`pii_redactor.py`、`api.py`）：** `threading.Lock` 保护 `66 KB` `injection_clf.onnx` 推理，数学校验模 11 CPF/CNPJ（含 `XX.XXX.XXX/XXXX-XX`）+ Luhn PAN + Pix UUID（订单号零误报），服务端强制 `has_verified_tool_approval=False`，并运行 `600` 样本红队压测。
* **实测结果：** 对抗拦截 **`100%`**、PII 脱敏 **`100%`**、订单号误报 **`0%`**，CPU 延迟 **`0.1653 ms p50` / `0.6516 ms p99`**（比 `< 20 ms` 预算快 `30×`）。

### 子问题 3：不可预测的多轮对话与工具调用故障
* **问题：** 串联工具调用的 4–10 轮对话出现间歇性参数错误或死循环时，因缺少完整链路追踪与离线确定性回放，导致 MTTR 居高不下。
* **解决方案：**
  * **结构化 OTel/Langfuse 追踪（`tracer.ts`、`trace-store.ts`）：** 采集通过 `TraceSpanSchema` 与 `RecordedSessionSchema` 校验的多轮上下文、延迟（`TTFT`/`TPOT`）及 `tool_calls[]`。
  * **确定性故障回放（`failure-replay.ts`）+ Polars/DuckDB 诊断（`trace_analytics.py`）：** `trace-diagnostics` 自动定位故障热点，`replayFailedSession()` 基于录制 Mock 离线复现故障，并通过 `exportFailureToGoldenCase()` 直接沉淀为 `holdout` 回归测试集。
* **实测结果：** 自动识别 `refund_support` + `v2_regressed` 第 `2..5` 轮热点（最高 `15.86%` 幻觉率与 `18.74%` 工具错误率）并实现零外网确定性回放。

### 子问题 4：Token 成本与延迟失控（Agentic FinOps）
* **问题：** 将简单高频商户咨询直接发往昂贵慢速的 *frontier* 模型，严重侵蚀 `2 亿次/月` 规模下的单位经济效益并恶化延迟。
* **解决方案：**
  * **FinOps 网关（`model-router.ts`、`finops-budget.ts`）：** 动态分级路由（`slm_local` / `mid_tier` / `frontier`），默认禁用非信任客户端 `requested_tier` 覆盖，并强制原子预扣/幂等结算（免疫 `NaN` 污染与重复退款）。
  * **L3 驻留 SoA 语义缓存（`semantic_cache_soa.py`）：** 将 `16,384 × 64` `float32` 向量与 `domain_codes`、`prompt_ids`（支持回收）、`blake2b` `scope_hashes` 与服务端 `expires_at_ms` 紧凑存储，使用 `threading.RLock` 与 **Numba `@njit(parallel=True)`** 并行检索。
* **实测结果：** 热点内存仅 **`4.2500 MiB`**，检索 **`4.68 ms p50`**，单千次调用成本降低 **`63.32%`**（`$4.5901 → $1.6838`）。

### 子问题 5：生产弹性与边界安全加固缺失
* **问题：** 外部大模型 `429`/`503` 抖动、缺失熔断降级及并发/路径/注入边界缺陷威胁 `6,500 万` 用户可用性。
* **解决方案：**
  * **熔断器与降级链（`resilience.ts`、`circuit-breaker.ts`）：** `Closed → Open → HalfOpen` 状态机、指数退避重试、多上游降级及 `.strict()` 契约。
  * **TLA+ 形式化验证（`@ts-model-checker/core`）与 4 轮安全审计（`run-1` → `run-4`）：** 穷举验证状态空间并完成 fail-closed `X-Internal-Token`、HTTP 超时防 Slowloris、`O_NOFOLLOW` 路径隔离、非 root `@sha256` 容器镜像及 `LLMOPS_REQUIRE_ONNX=1` 加固。
* **实测结果：** 三项 TLA+ 模型（`13`/`16`/`6` 状态）全部 **PASSED**；PR #8 与 PR #9 合并后确认漏洞归 **0**。

---

## 3. 已验证不变量定理（TOP）与云端演进

* **T1（DOP 纯度）：** `import-linter` 维持 `2/2` 契约，禁止 `domain/` 与 `transformations/` 导入 `effects` 或 `pandas`。
* **T2（Eval Gate）：** `PromptLifecycleEvalGate` + `evaluatePrompt()` 在编译期杜绝跳过评估上线。
* **T3（安全与权限）：** `Hypothesis` 证明有效 PII 脱敏 `100%` 且订单号零误报。
* **T4（FinOps 与隔离）：** TLA+ 与 `fast-check` 证明预算非负且跨域/跨版本/过期缓存零误命中。
* **T5（弹性）：** 证明冷却期内 `OPEN` 状态零直发且无死锁终止。

云端通过 [docker-compose.yml](../docker-compose.yml) 集成 `Langfuse + ClickHouse + PostgreSQL + Redis + Prometheus + Grafana` 与 `@sha256` 锁定镜像，仅需替换 `effects/` 适配层（[HOW-SCALE-TO-CLOUD.zh-CN.md](HOW-SCALE-TO-CLOUD.zh-CN.md)）。
