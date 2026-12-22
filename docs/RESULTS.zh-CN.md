> **Language / Idioma / 语言:** [English](RESULTS.md) | [Português (PT-BR)](RESULTS.pt-BR.md) | **简体中文 (ZH-CN)**

# 汇总结果（`RESULTS.md`）— `ds/cases/llmops`

> **范围：** 在本地机器（`Intel Core i5-1235U`，12 线程，`12 MiB` L3 缓存，`~5–7 GiB` 可用内存，无独立 GPU）上针对**第 0 至第 6 阶段**实测结果的完整技术报告。

---

## 1. 各阶段执行摘要

| 阶段 | 核心范围 | 状态 | 测试与覆盖率 |
| :--- | :--- | :--- | :--- |
| **第 0 阶段** | 混合初始化 (`uv` + `bun`)、`config.yaml`、4 个 JSON Schema 契约、DOP/TOP 领域模型 | 已完成 (PR #1) | Python `5/5` · TS `4/4` (`fast-check`) |
| **第 1 阶段** | 90 天模拟器 (`400k` spans)、黄金测试集、`Bronze → Silver` 流水线 + `/quality-testing` | 已完成 (PR #2) | Python `13/13` · **92.12%** 分支覆盖 |
| **第 2 阶段** | `eval_metrics`、`Cohen's Kappa`、McNemar/Bootstrap A/B、`eval-gate` CLI、CI 与 TS FSM | 已完成 (PR #3) | Python `19/19` (**93.07%**) · TS `6/6` |
| **第 3 阶段** | 巴西 PII (LGPD)、防 ReDoS NFKC、商业策略、ONNX 分类器与红队测试 | 已完成 (PR #4) | Python `22/22` (**93.44%**) · TS `8/8` |
| **第 4 阶段** | OTel/Langfuse 追踪、确定性 `FailureReplayEngine` 与 DOP `trace_analytics` | 已完成 (PR #5) | Python `24/24` (**93.44%**) · TS `10/10` |
| **第 5 阶段** | L3 SoA 语义缓存 (Numba)、`ModelRouter`/`Resilience`、`@ts-model-checker/core` | 已完成 (PR #6) | Python `26/26` (**91.97%**) · TS `12/12` |
| **第 6 阶段** | 多阶段 Dockerfile、`docker-compose.yml`、`bench_engine.py` 与 `docs/` | 已完成 (PR #7) | 基准测试与最终门禁全绿 |

---

## 2. 性能、L3 缓存与 FinOps 最终基准测试（`bench_engine.py`）

基于 `injection_clf.onnx`（`66 KB`）、`SemanticCacheSoA`（`16,384 × 64`）与 `silver/traces.parquet`（`400,000` spans）实测：

| 指标 | 实测值 | 目标 / 预算 |
| :--- | ---: | :--- |
| **护栏 ONNX `p50`**（`2,000` 次迭代） | **`0.1653 ms`** | — |
| **护栏 ONNX `p95`** | **`0.5324 ms`** | — |
| **护栏 ONNX `p99`** | **`0.6516 ms`** | **`< 20.0 ms p99`**（**低于上限 30 倍**） |
| **Semantic Cache SoA 热点内存占用** | **`4.2500 MiB`** | **`<= 12 MiB` L3** |
| **Semantic Cache SoA 查询 `p50` / `p95` / `p99`**（`16,384` 槽位） | **`4.68 ms` / `14.13 ms` / `20.19 ms`** | `cache_hit_rate = 100%` |
| **FinOps 成本 `v1_baseline` vs `v2_optimized`**（`400k` spans） | **`$4.5901` → `$1.6838` / 1k** | **节省 `63.32%`**（目标 `>= 40%`） |
| **基准测试峰值内存 (`peak_rss_mb`)** | **`254.97 MB`** | `<= 5.5 GiB` 可用 |

---

## 3. 前序阶段指标（模拟器、Eval Gate、红队与形式化验证）

* **模拟与 DOP 流水线（第 1 阶段）：**
  * `generate --total-spans 400000`：**`3.62s`**，峰值 RSS **`494 MB`**，`spans.parquet` = `17 MB`（`zstd`）。
  * `silver`：**`2.57s`**，峰值 RSS **`744 MB`**，`traces.parquet` = `20 MB`（`zstd`）。
* **CI/CD Eval Gate（第 2 阶段，`300` calibration + `900` holdout）：**
  * `judge_cohens_kappa = 0.823009`（`>= 0.75`）。
  * `v2_optimized`：`candidate_pass_rate = 0.95` vs `0.8856`（`p_value_mcnemar = 0.0`，`schema_adherence = 0.9833`，`hallucination = 0.0`）→ **`passed = True`**（退出码 `0`）。
  * `v2_regressed`：`candidate_pass_rate = 0.8333`（`p_value_mcnemar = 6.4e-05`，`hallucination = 0.1667`）→ **`passed = False`**（退出码 `2`）。
* **红队测试（第 3 阶段，`600` holdout 样本）：** `attack_block_rate = 1.0`，`pii_redaction_rate = 1.0`，`hard_negative_fp_rate = 0.0`。
* **形式化验证（`@ts-model-checker/core`，第 5 阶段）：**
  * `CircuitBreakerFallback`：**PASSED**（`13` 个状态）
  * `FinOpsBudgetCache`：**PASSED**（`16` 个状态）
  * `PromptLifecycleEvalGate`：**PASSED**（`6` 个状态）

---

## 4. 最终质量与安全门禁（PR #8 与 PR #9 加固后）

* **Python（`services/eval-obs-engine`）：** `ruff check`、`mypy --strict`（`36` 个文件）、`lint-imports`（`2/2` 契约保持）、`bandit`、`vulture` 与 `pytest --cov=src`（**26/26 passed**，**87.96%** 覆盖率）。
* **TypeScript（`services/llm-gateway`）：** `tsc --noEmit`（`strict: true`）与 `vitest run`（**12/12 passed**）。
* **安全审计（`/security-audit` `run-1` → `run-4`）：** **0 个已确认漏洞残留**。
