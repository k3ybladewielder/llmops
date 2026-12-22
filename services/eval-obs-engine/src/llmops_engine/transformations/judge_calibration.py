"""Pure statistical calibration of LLM-as-a-Judge against human ground truth."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from llmops_engine.domain.constants import MIN_JUDGE_COHENS_KAPPA
from llmops_engine.domain.result import Err, Ok, PolicyConfigError, Result


@dataclass(frozen=True, slots=True)
class JudgeCalibrationReport:
    """Calibration metrics comparing judge verdicts against human labels."""

    sample_size: int
    cohens_kappa: float
    exact_agreement: float
    human_positive_rate: float
    judge_positive_rate: float
    positive_bias: float
    calibrated: bool


def cohens_kappa(human_labels: Sequence[bool], judge_labels: Sequence[bool]) -> float:
    """Compute Cohen's Kappa in [-1.0, 1.0] for two aligned binary raters."""
    n = len(human_labels)
    if n == 0 or n != len(judge_labels):
        raise ValueError("human_labels and judge_labels must be non-empty and equal length")

    tp = sum(1 for h, j in zip(human_labels, judge_labels, strict=True) if h and j)
    tn = sum(1 for h, j in zip(human_labels, judge_labels, strict=True) if (not h) and (not j))
    fp = sum(1 for h, j in zip(human_labels, judge_labels, strict=True) if (not h) and j)
    fn = sum(1 for h, j in zip(human_labels, judge_labels, strict=True) if h and (not j))

    p_o = (tp + tn) / n
    p_yes_h = (tp + fn) / n
    p_yes_j = (tp + fp) / n
    p_no_h = (tn + fp) / n
    p_no_j = (tn + fn) / n
    p_e = (p_yes_h * p_yes_j) + (p_no_h * p_no_j)

    if p_e >= 1.0 - 1e-12:
        return 1.0 if p_o >= 1.0 - 1e-12 else 0.0
    raw = (p_o - p_e) / (1.0 - p_e)
    return max(-1.0, min(1.0, raw))


def calibrate_judge(
    human_labels: Sequence[bool],
    judge_labels: Sequence[bool],
    min_kappa: float = MIN_JUDGE_COHENS_KAPPA,
) -> Result[JudgeCalibrationReport, PolicyConfigError]:
    """Validate judge alignment against human labels and measure systematic bias."""
    n = len(human_labels)
    if n == 0 or n != len(judge_labels):
        return Err(
            PolicyConfigError(
                field="calibration_labels",
                reason="Human and judge label sequences must be non-empty and equal length",
            )
        )

    kappa = cohens_kappa(human_labels, judge_labels)
    exact = sum(1 for h, j in zip(human_labels, judge_labels, strict=True) if h == j) / n
    human_pos = sum(1 for h in human_labels if h) / n
    judge_pos = sum(1 for j in judge_labels if j) / n
    bias = judge_pos - human_pos

    return Ok(
        JudgeCalibrationReport(
            sample_size=n,
            cohens_kappa=kappa,
            exact_agreement=exact,
            human_positive_rate=human_pos,
            judge_positive_rate=judge_pos,
            positive_bias=bias,
            calibrated=kappa >= min_kappa,
        )
    )
