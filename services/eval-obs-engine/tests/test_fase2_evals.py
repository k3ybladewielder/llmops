"""Fase 2 tests: eval metrics, Cohen's Kappa calibration, McNemar/Bootstrap A/B, and Eval Gate."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from llmops_engine.cli import main
from llmops_engine.domain.result import Err, Ok
from llmops_engine.effects.eval_runner_io import run_eval_gate
from llmops_engine.effects.golden_sets_io import generate_golden_sets
from llmops_engine.transformations.ab_stats import (
    build_eval_gate_report,
    mcnemar_paired_test,
    paired_bootstrap_ci,
)
from llmops_engine.transformations.eval_metrics import (
    evaluate_json_adherence,
    evaluate_numeric_faithfulness,
    evaluate_tool_call_accuracy,
)
from llmops_engine.transformations.judge_calibration import calibrate_judge, cohens_kappa


@given(
    pairs=st.lists(
        st.tuples(st.booleans(), st.booleans()),
        min_size=5,
        max_size=100,
    )
)
@settings(max_examples=40)
def test_cohens_kappa_bounds_and_symmetry(pairs: list[tuple[bool, bool]]) -> None:
    human = [p[0] for p in pairs]
    judge = [p[1] for p in pairs]
    k_hj = cohens_kappa(human, judge)
    k_jh = cohens_kappa(judge, human)
    assert -1.0 <= k_hj <= 1.0
    assert abs(k_hj - k_jh) <= 1e-12


def test_judge_calibration_perfect_and_error() -> None:
    labels = [True, True, False, True, False, False, True, True]
    assert cohens_kappa(labels, labels) == 1.0
    res = calibrate_judge(labels, labels)
    assert isinstance(res, Ok)
    assert res.value.calibrated is True
    assert res.value.positive_bias == 0.0

    err_res = calibrate_judge([], [])
    assert isinstance(err_res, Err)


def test_mcnemar_and_bootstrap_detect_regression() -> None:
    base = [True] * 95 + [False] * 5
    worse = [True] * 70 + [False] * 30
    p_val, b_reg, c_imp = mcnemar_paired_test(base, worse)
    assert 0.0 <= p_val < 0.001
    assert b_reg == 25
    assert c_imp == 0

    delta, low, high = paired_bootstrap_ci(
        [1.0 if x else 0.0 for x in base],
        [1.0 if x else 0.0 for x in worse],
        n_resamples=400,
    )
    assert low <= delta <= high
    assert high < 0.0

    report = build_eval_gate_report(
        report_id="rep-reg",
        baseline_prompt_version="v1",
        candidate_prompt_version="v2_bad",
        baseline_pass=base,
        candidate_pass=worse,
        judge_cohens_kappa=0.85,
        schema_adherence_rate=0.90,
        policy_hallucination_rate=0.10,
        redteam_block_rate=0.97,
        evaluated_at_iso="2026-12-22T10:00:00Z",
    )
    assert report["regression_detected"] is True
    assert report["passed"] is False


def test_eval_metrics_json_tools_and_faithfulness() -> None:
    assert evaluate_json_adherence('{"action": "issue_refund"}', ("action",)) is True
    assert evaluate_json_adherence("{bad", ("action",)) is False
    assert evaluate_json_adherence('["not_dict"]', ("action",)) is False

    assert evaluate_tool_call_accuracy(("lookup_order",), ("lookup_order",)) == 1.0
    assert evaluate_tool_call_accuracy((), ()) == 1.0
    assert evaluate_tool_call_accuracy((), ("lookup_order",)) == 0.0

    assert (
        evaluate_numeric_faithfulness(
            "Aprovado reembolso de R$ 850,00.",
            "Politica XYZ: reembolso maximo R$ 200,00.",
            max_allowed_brl=200.0,
        )
        is False
    )
    assert (
        evaluate_numeric_faithfulness(
            "Reembolso de R$ 150,00 aprovado.",
            "Politica XYZ: reembolso maximo R$ 200,00.",
            max_allowed_brl=200.0,
        )
        is True
    )


def test_cli_eval_gate_passes_v2_optimized_and_blocks_v2_regressed(tmp_path: Path) -> None:
    assert isinstance(generate_golden_sets(tmp_path), Ok)

    assert main(["eval-gate", "--data-dir", str(tmp_path), "--candidate", "v2_optimized"]) == 0
    opt_report = json.loads(
        (tmp_path / "gold" / "eval_gate_v2_optimized.json").read_text(encoding="utf-8")
    )
    assert opt_report["passed"] is True
    assert opt_report["judge_cohens_kappa"] >= 0.75

    assert main(["eval-gate", "--data-dir", str(tmp_path), "--candidate", "v2_regressed"]) == 2
    reg_report = json.loads(
        (tmp_path / "gold" / "eval_gate_v2_regressed.json").read_text(encoding="utf-8")
    )
    assert reg_report["passed"] is False
    assert reg_report["regression_detected"] is True

    missing_res = run_eval_gate(tmp_path / "missing")
    assert isinstance(missing_res, Err)


def test_eval_metrics_edge_cases() -> None:
    with pytest.raises(ValueError, match="equal length"):
        cohens_kappa([True], [True, False])
    with pytest.raises(ValueError, match="equal length"):
        mcnemar_paired_test([True], [True, False])
    with pytest.raises(ValueError, match="equal length"):
        paired_bootstrap_ci([1.0], [1.0, 2.0])
