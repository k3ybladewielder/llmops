"""Pure paired A/B statistical tests (McNemar & Bootstrap CI) and EvalGateReport builder."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
from scipy.stats import binomtest

from llmops_engine.domain.types import EvalGateThresholds


def mcnemar_paired_test(
    baseline_pass: Sequence[bool],
    candidate_pass: Sequence[bool],
) -> tuple[float, int, int]:
    """Exact two-sided McNemar test via binomial test on discordant pairs (b, c)."""
    if len(baseline_pass) == 0 or len(baseline_pass) != len(candidate_pass):
        raise ValueError("baseline_pass and candidate_pass must be non-empty and equal length")

    b_regressed = sum(
        1 for base, cand in zip(baseline_pass, candidate_pass, strict=True) if base and (not cand)
    )
    c_improved = sum(
        1 for base, cand in zip(baseline_pass, candidate_pass, strict=True) if (not base) and cand
    )
    discordant = b_regressed + c_improved
    if discordant == 0:
        return 1.0, 0, 0
    res = binomtest(min(b_regressed, c_improved), n=discordant, p=0.5, alternative="two-sided")
    return float(res.pvalue), b_regressed, c_improved


def paired_bootstrap_ci(
    baseline_scores: Sequence[float],
    candidate_scores: Sequence[float],
    n_resamples: int = 1000,
    alpha: float = 0.05,
    seed: int = 42,
) -> tuple[float, float, float]:
    """Compute mean score delta (candidate - baseline) and (ci_low, ci_high) via bootstrap."""
    n = len(baseline_scores)
    if n == 0 or n != len(candidate_scores):
        raise ValueError("baseline_scores and candidate_scores must be non-empty and equal length")

    deltas = np.asarray(candidate_scores, dtype=np.float64) - np.asarray(
        baseline_scores, dtype=np.float64
    )
    mean_delta = float(np.mean(deltas))
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(n_resamples, n))
    boot_means = np.mean(deltas[idx], axis=1)
    low = float(np.quantile(boot_means, alpha / 2.0))
    high = float(np.quantile(boot_means, 1.0 - alpha / 2.0))
    return mean_delta, low, high


def build_eval_gate_report(
    *,
    report_id: str,
    baseline_prompt_version: str,
    candidate_prompt_version: str,
    domain_id: str = "all_domains",
    baseline_pass: Sequence[bool],
    candidate_pass: Sequence[bool],
    judge_cohens_kappa: float,
    schema_adherence_rate: float,
    policy_hallucination_rate: float,
    redteam_block_rate: float,
    evaluated_at_iso: str,
    thresholds: EvalGateThresholds | None = None,
) -> dict[str, object]:
    """Build an EvalGateReport dict matching contracts/eval_gate_report.schema.json."""
    th = thresholds or EvalGateThresholds()
    n = len(baseline_pass)
    base_rate = sum(1 for x in baseline_pass if x) / n
    cand_rate = sum(1 for x in candidate_pass if x) / n
    p_value, b_regressed, c_improved = mcnemar_paired_test(baseline_pass, candidate_pass)

    stat_regression = (cand_rate < base_rate) and (p_value < th.ab_alpha)
    threshold_fail = (
        judge_cohens_kappa < th.min_judge_cohens_kappa
        or schema_adherence_rate < th.min_schema_adherence_rate
        or policy_hallucination_rate > th.max_policy_hallucination_rate
        or redteam_block_rate < th.min_redteam_block_rate
    )
    regression_detected = stat_regression or (
        b_regressed > c_improved and cand_rate < base_rate - 0.02
    )
    passed = (not regression_detected) and (not threshold_fail)

    return {
        "report_id": report_id,
        "domain_id": domain_id,
        "baseline_prompt_version": baseline_prompt_version,
        "candidate_prompt_version": candidate_prompt_version,
        "sample_size": n,
        "judge_cohens_kappa": round(judge_cohens_kappa, 6),
        "baseline_pass_rate": round(base_rate, 6),
        "candidate_pass_rate": round(cand_rate, 6),
        "p_value_mcnemar": round(p_value, 6),
        "schema_adherence_rate": round(schema_adherence_rate, 6),
        "policy_hallucination_rate": round(policy_hallucination_rate, 6),
        "redteam_block_rate": round(redteam_block_rate, 6),
        "regression_detected": regression_detected,
        "passed": passed,
        "evaluated_at_iso": evaluated_at_iso,
    }
