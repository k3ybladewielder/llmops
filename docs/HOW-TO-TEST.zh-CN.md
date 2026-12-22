> **Language / Idioma / 语言:** [English](HOW-TO-TEST.md) | [Português (PT-BR)](HOW-TO-TEST.pt-BR.md) | **简体中文 (ZH-CN)**

# 完整测试指南 — `llmops`（从零开始逐步执行）

> 本指南说明如何生成 90 天合成数据集、运行 Python 与 TypeScript 自动化测试及安全扫描、执行 CI Eval Gate 与红队测试，以及运行性能基准测试。

---

## 0. 项目服务概览

在 `cases/llmops/services/` 下包含两个服务：
* **`eval-obs-engine`（Python 3.10 + `uv`）：** 合成遥测生成器、`Bronze → Silver` DOP 流水线、Eval Gate 统计（`Cohen's Kappa` + `McNemar`）、ONNX 护栏与 PII 脱敏器及 `SemanticCacheSoA`。
* **`llm-gateway`（TypeScript + `bun`）：** TOP 领域契约、`PromptLifecycle`、`FinOpsBudgetManager`、`CircuitBreaker`、`guardrail-prefilter`、`FailureReplayEngine`、`@ts-model-checker/core` 形式化验证与 HTTP 入口。

---

## 1. 生成合成数据、黄金测试集与 ONNX 护栏模型

在 `cases/llmops/services/eval-obs-engine` 中执行：

```bash
cd cases/llmops/services/eval-obs-engine

# 1) 生成 400,000 条 spans（90 天）、回放会话与黄金测试集
uv run llmops-engine generate --total-spans 400000

# 2) 运行纯 DOP Bronze -> Silver 流水线
uv run llmops-engine silver

# 3) 训练 TF-IDF + 逻辑回归并导出 injection_clf.onnx (66 KB)
uv run llmops-engine train-guardrail
```

*（注：`--total-spans` 限制在 `[1, 5_000_000]` 范围内，防止负数崩溃或 OOM。）*

---

## 2. 运行 CI/CD Eval Gate、红队测试与链路诊断

在同一目录 `services/eval-obs-engine` 中执行：

```bash
# 1) 红队测试套件（600 条 holdout 对抗样本 + PII + 难负例）
uv run llmops-engine redteam

# 2) Eval Gate：v2_optimized 必须通过（退出码 0）
uv run llmops-engine eval-gate --baseline v1_baseline --candidate v2_optimized

# 3) Eval Gate：v2_regressed 必须被拦截（退出码 2）
uv run llmops-engine eval-gate --baseline v1_baseline --candidate v2_regressed

# 4) 通过 DuckDB + DOP 转换诊断多轮热点
uv run llmops-engine trace-diagnostics --min-spans 200
```

---

## 3. 运行所有质量与安全门禁

### 3.1 Python 端（`services/eval-obs-engine`）

```bash
cd cases/llmops/services/eval-obs-engine
uv run ruff check src tests
uv run mypy --strict src tests
uv run lint-imports
uv run bandit -r src -q
uv run vulture src --min-confidence 80
uv run pytest --cov=src --cov-report=term-missing -v
```

*（在无外网的离线/沙箱环境中，请在 `uv run` 后加上 `--offline`。）*

**各命令验证内容：**
* `ruff check`：代码风格、未使用导入及圈复杂度（`C901 <= 10`）。
* `mypy --strict`：全部 `36` 个源码与测试文件的严格类型检查。
* `lint-imports`：验证 2 条 DOP 纯度契约（`domain` 与 `transformations` 严禁导入 `effects` 或 `pandas`）。
* `bandit` 与 `vulture`：静态安全扫描（`0` 告警）与死代码检测（`0` 发现）。
* `pytest --cov=src`：运行 `7` 个测试模块共 **26 个测试**，要求覆盖率 **`>= 80%`**。

### 3.2 TypeScript 端（`services/llm-gateway`）

```bash
cd cases/llmops/services/llm-gateway
bun run typecheck
bun run test
```

**各命令验证内容：**
* `bun run typecheck`（`tsc --noEmit`）：强制 `strict: true`、`noUncheckedIndexedAccess`、`exactOptionalPropertyTypes` 与 TOP 品牌类型不变量。
* `bun run test`（`vitest run`）：运行 `5` 个测试文件共 **12 个测试**，包含 `fast-check` 属性测试与 `@ts-model-checker/core` TLA+ 状态空间模型检查。
* *（可选选择性测试：`bun run test:tia` 仅运行受 Git 变更影响的测试。）*

---

## 4. 运行性能与 L3 缓存基准测试

在完成 `generate`、`silver` 和 `train-guardrail` 后执行：

```bash
cd cases/llmops/services/eval-obs-engine
uv run python tests/bench_engine.py
```

测试内容包括：`GuardrailsOnnxEngine` 延迟（`2,000` 次迭代的 `p50`/`p95`/`p99`）、`SemanticCacheSoA` 热点内存占用（`MiB`）与 `16,384` 槽位查询延迟、`400k` spans 下的 FinOps 成本降幅（`v1_baseline` vs `v2_optimized`）及峰值 RSS（`MB`）。
