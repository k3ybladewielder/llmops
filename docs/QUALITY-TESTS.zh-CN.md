> **Language / Idioma / 语言:** [English](QUALITY-TESTS.md) | [Português (PT-BR)](QUALITY-TESTS.pt-BR.md) | **简体中文 (ZH-CN)**

# 测试目录、质量指标与结果解读 — `llmops`

> **最近验证时间：** `2026-12-22` · **运行环境：** Local-First POC ([MACHINE.md](../.docs/MACHINE.md)) · **执行命令：** [HOW-TO-TEST.zh-CN.md](./HOW-TO-TEST.zh-CN.md)。

本文档汇集 `cases/llmops` 中所有 Python 与 TypeScript 测试、形式化验证、安全审计与性能基准，说明每项指标的含义及其验证结论。

---

## 1. 最新门禁验证汇总（`2026-12-22`）

| 类别 | 服务 | 工具 / 命令 | 实测结果 | 目标 / 门禁 |
| :--- | :--- | :--- | :--- | :---: |
| **代码规范与复杂度 (`C901`)** | Python | `ruff check src tests` | **All checks passed** (`CC <= 10`) | 0 错误 |
| **严格类型检查** | Python | `mypy --strict src tests` | **0 issues**（`36` 个文件） | 0 错误 |
| **架构纯度 (DOP)** | Python | `lint-imports` | **2 contracts kept, 0 broken**（`58` 文件，`145` 依赖） | 0 违规 |
| **静态安全扫描 (SAST)** | Python | `bandit -r src -q` | **0 告警** | 0 中高危 |
| **死代码检测** | Python | `vulture src --min-confidence 80` | **0 发现** | 0 |
| **单元测试与覆盖率** | Python | `pytest --cov=src --cov-report=term-missing` | **26 passed · `87.96%` 覆盖率** | `>= 80%` |
| **严格类型检查 (TOP)** | TypeScript | `tsc --noEmit` | **0 错误** | 0 错误 |
| **单元、属性与形式化测试** | TypeScript | `vitest run` | **5 个文件，12 passed** | 100% 通过 |
| **形式化验证 (TLA+)** | TypeScript | `@ts-model-checker/core` | **`PASSED`**（`CircuitBreakerFallback`、`FinOpsBudgetCache`、`PromptLifecycleEvalGate`） | `PASSED` |
| **全量安全审计 (Full Mode)** | 双端 + 基建 | `/security-audit`（`run-1`→`run-4`） | **0 个已确认漏洞残留** | 0 确认漏洞 |
| **核心基准测试 (阶段 6)** | Python | `tests/bench_engine.py` | **ONNX `0.6516 ms p99` · 缓存 `4.25 MiB` · FinOps `-63.32%`** | `< 20 ms p99`, `<= 12 MiB` |

---

## 2. 测试套件目录

### 2.1 Python（`services/eval-obs-engine/tests/`）
1. **[test_fase0_contracts.py](../services/eval-obs-engine/tests/test_fase0_contracts.py)：** 验证 `config.yaml` 与 `domain/constants.py` 同步、校验 `contracts/` 下 4 个 JSON Schema、断言 `SemanticCacheSoA` 满足 `12 MiB` L3 缓存上限，并测试 `scan_parquet`/`write_parquet` 路径隔离。
2. **[test_regression_fase1.py](../services/eval-obs-engine/tests/test_regression_fase1.py) & [test_properties_dop.py](../services/eval-obs-engine/tests/test_properties_dop.py)：** 使用 `Hypothesis` 属性测试验证 CPF/CNPJ/Luhn PAN 生成、11 位订单号难负例、`bronze_to_silver` 幂等性以及无重叠黄金测试集生成。
3. **[test_fase2_evals.py](../services/eval-obs-engine/tests/test_fase2_evals.py)：** 验证 `Cohen's Kappa`、裁判模型校准（`>= 0.75`）、`McNemar` + Bootstrap 回归检测、JSON/工具调用/忠实度指标，以及 CLI `eval-gate` 放行 `v2_optimized` 并拦截 `v2_regressed`。
4. **[test_fase3_guardrails.py](../services/eval-obs-engine/tests/test_fase3_guardrails.py)：** 测试 PII/LGPD 脱敏（含 `XX.XXX.XXX/XXXX-XX` 格式 CNPJ 与 Unicode `Cf` 清除）、商业策略（`R$ 1.500,00` 与带重音葡语 `"crédito aprovado"`）、ONNX 训练导出及 `600` 条红队测试。
5. **[test_fase4_trace_analytics.py](../services/eval-obs-engine/tests/test_fase4_trace_analytics.py)：** 验证 `trace_analytics` 非法 Schema 拦截及多轮热点排序（`refund_support` + `v2_regressed` 第 `2..5` 轮）。
6. **[test_fase5_dod_cache.py](../services/eval-obs-engine/tests/test_fase5_dod_cache.py)：** 验证 `SemanticCacheSoA` 按 `(domain_id, prompt_version, scope_key)` 与 TTL 的严格隔离，以及 FastAPI 路由在未配置 `LLMOPS_INTERNAL_API_TOKEN` 时的 `503` fail-closed、服务端强制 `has_verified_tool_approval=False` 及 `/cache/insert` 注入拦截。

### 2.2 TypeScript（`services/llm-gateway/tests/`）
7. **[fase0.top.test.ts](../services/llm-gateway/tests/fase0.top.test.ts)：** 验证 `PromptLifecycle` 晋升/回滚、`fast-check` FinOps `TokenBudget` 非负性与 `NaN` 防护、`CircuitBreaker` 状态转换及 Zod 严格校验（拦截客户端 `role: "system"`）。
8. **[fase2.eval-gate.test.ts](../services/llm-gateway/tests/fase2.eval-gate.test.ts)：** 测试 `parseEvalGateReport` 与 `PromptLifecycle` 集成，拦截 `v2_regressed` 与 `DOMAIN_MISMATCH`。
9. **[guardrails.redteam.test.ts](../services/llm-gateway/tests/guardrails.redteam.test.ts)：** 验证 `NFKC` + `\p{Cf}` 规范化、千分位 `REFUND_ALCADA_EXCEEDED`（`R$ 1.500,00`）、重音葡语 `CREDIT_UNAUTHORIZED_PROMISE`（`"crédito aprovado"`）及亚毫秒级预过滤延迟。
10. **[fase4.tracing.replay.test.ts](../services/llm-gateway/tests/fase4.tracing.replay.test.ts)：** 测试 OTel `TraceSpan` 校验、`LocalTraceStore` Zod JSONL 加载、离线 `replayFailedSession` 与失败样本导出至 `holdout`。
11. **[fase5.formal-models.test.ts](../services/llm-gateway/tests/fase5.formal-models.test.ts)：** 使用 `@ts-model-checker/core` 对 `CircuitBreakerFallback`（`13` 个状态）、`FinOpsBudgetCache`（`16` 个状态）与 `PromptLifecycleEvalGate`（`6` 个状态）进行穷举状态空间验证。

---

## 3. 指标解读

* **Python 覆盖率（`87.96%`）与 `import-linter`（`2/2 kept`）：** 在加入 `O_NOFOLLOW` 路径隔离、并发锁与鉴权保护后仍保持高测试覆盖率，同时从机制上保证 `domain/` 与 `transformations/` 不含 I/O 与 `pandas`。
* **ONNX 护栏延迟（`0.6516 ms p99` vs. `20 ms` 平台目标）：** CPU 上运行 `TF-IDF + 逻辑回归` ONNX 模型为平台总开销留出超过 `19 ms` 余量，无需 GPU。
* **语义缓存 L3 占用（`4.25 MiB`）：** 完全驻留于 `12 MiB` CPU L3 缓存内。
* **FinOps 成本降幅（`-63.32%`）：** `slm_local` 路由叠加语义缓存将每千条 span 模拟成本从 `\$4.5901`（`v1_baseline`）降至 `\$1.6838`（`v2_optimized`）。
* **安全审计闭环（`run-1` → `run-4`）：** 两轮全量审计共发现并修复 `29` 个已确认问题（`PR #8` 与 `PR #9`），最终达到 **0 个已确认漏洞**与 **0 个待验证项**。
