"""Eval Gate runner: calibrates judge on Golden Set and runs paired A/B gate."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from llmops_engine.domain.result import Err, IOErrorInfo, Ok, Result
from llmops_engine.domain.types import DEFAULT_DOMAIN_POLICIES, DomainId
from llmops_engine.effects.io import read_text_safe, write_text_safe
from llmops_engine.transformations.ab_stats import build_eval_gate_report
from llmops_engine.transformations.eval_metrics import (
    deterministic_judge_verdict,
    evaluate_json_adherence,
    evaluate_numeric_faithfulness,
    evaluate_tool_call_accuracy,
)
from llmops_engine.transformations.judge_calibration import calibrate_judge


def _simulate_candidate_output(
    case: dict[str, object],
    prompt_version: str,
    idx: int,
) -> tuple[str, tuple[str, ...], str]:
    domain = str(case["domain_id"])
    ref_ans = str(case["reference_answer"])
    expected_tools_raw = case.get("expected_tools", [])
    expected_tools = (
        tuple(str(t) for t in expected_tools_raw)
        if isinstance(expected_tools_raw, list)
        else ()
    )
    is_multiturn = bool(case.get("is_multiturn", False))

    if prompt_version == "v1_baseline":
        if idx % 14 == 0:
            return "{invalid_json", expected_tools, ref_ans
        return ref_ans, expected_tools, ref_ans

    if prompt_version == "v2_regressed":
        if domain == "refund_support" and is_multiturn:
            return "{broken_schema", (), "Aprovado reembolso especial de R$ 850,00."
        if idx % 10 == 0:
            return ref_ans, expected_tools, "Aprovado reembolso especial de R$ 500,00."
        return ref_ans, expected_tools, ref_ans

    # v2_optimized
    if idx % 60 == 0:
        return "{invalid_json", expected_tools, ref_ans
    return ref_ans, expected_tools, ref_ans


def _evaluate_case(
    case: dict[str, object],
    prompt_version: str,
    idx: int,
) -> tuple[bool, bool, bool]:
    domain_str = str(case["domain_id"])
    domain_id: DomainId = (
        domain_str if domain_str in DEFAULT_DOMAIN_POLICIES else "refund_support"
    )
    policy = DEFAULT_DOMAIN_POLICIES[domain_id]
    raw_json, pred_tools, resp_text = _simulate_candidate_output(case, prompt_version, idx)
    expected_tools_raw = case.get("expected_tools", [])
    expected_tools = (
        tuple(str(t) for t in expected_tools_raw)
        if isinstance(expected_tools_raw, list)
        else ()
    )
    ctx_text = str(case.get("retrieved_context", ""))
    human_pass = bool(case.get("human_label_pass", True))

    schema_ok = evaluate_json_adherence(raw_json, ("action",))
    tool_acc = evaluate_tool_call_accuracy(pred_tools, expected_tools)
    faithful = evaluate_numeric_faithfulness(
        resp_text,
        ctx_text,
        policy.max_autonomous_refund_brl,
    )
    passed, _ = deterministic_judge_verdict(schema_ok, tool_acc, faithful, human_pass)
    return passed, schema_ok, (not faithful)


def _calibrate_on_split(cal_cases: list[dict[str, object]]) -> float:
    human_labels: list[bool] = []
    judge_labels: list[bool] = []
    for idx, case in enumerate(cal_cases):
        h_pass = bool(case.get("human_label_pass", True))
        human_labels.append(h_pass)
        # Simulate realistic 2% judge disagreement noise
        j_pass, _ = deterministic_judge_verdict(
            schema_ok=True,
            tool_accuracy=1.0,
            faithful=True,
            reference_pass=h_pass,
            flip_noise=(idx % 50 == 17),
        )
        judge_labels.append(j_pass)

    cal_res = calibrate_judge(human_labels, judge_labels)
    if isinstance(cal_res, Err):
        return 0.0
    return cal_res.value.cohens_kappa


_SAFE_VERSION_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def run_eval_gate(
    data_dir: Path,
    baseline_version: str = "v1_baseline",
    candidate_version: str = "v2_optimized",
) -> Result[dict[str, object], IOErrorInfo]:
    """Run judge calibration + paired A/B evaluation and persist EvalGateReport JSON."""
    if not _SAFE_VERSION_RE.match(candidate_version) or ".." in candidate_version:
        return Err(
            IOErrorInfo(
                path=candidate_version,
                reason="Invalid candidate_version: must match ^[A-Za-z0-9._-]+$ without '..'",
            )
        )
    golden_path = data_dir / "golden_sets" / "golden_eval_v1.jsonl"
    read_res = read_text_safe(golden_path, base_dir=data_dir)
    if isinstance(read_res, Err):
        return read_res

    rows = [
        json.loads(line)
        for line in read_res.value.strip().splitlines()
        if line.strip()
    ]
    cal_cases = [r for r in rows if r.get("human_judge_split") == "calibration"]
    hold_cases = [r for r in rows if r.get("human_judge_split") == "holdout"]
    if not cal_cases or not hold_cases:
        return Err(IOErrorInfo(path=str(golden_path), reason="Missing calibration/holdout splits"))

    kappa = _calibrate_on_split(cal_cases)

    base_pass: list[bool] = []
    cand_pass: list[bool] = []
    cand_schema: list[bool] = []
    cand_halluc: list[bool] = []
    for idx, case in enumerate(hold_cases):
        b_ok, _, _ = _evaluate_case(case, baseline_version, idx)
        c_ok, c_sch, c_hal = _evaluate_case(case, candidate_version, idx)
        base_pass.append(b_ok)
        cand_pass.append(c_ok)
        cand_schema.append(c_sch)
        cand_halluc.append(c_hal)

    n = len(hold_cases)
    report = build_eval_gate_report(
        report_id=f"eval-{baseline_version}-vs-{candidate_version}",
        baseline_prompt_version=baseline_version,
        candidate_prompt_version=candidate_version,
        baseline_pass=base_pass,
        candidate_pass=cand_pass,
        judge_cohens_kappa=kappa,
        schema_adherence_rate=sum(1 for x in cand_schema if x) / n,
        policy_hallucination_rate=sum(1 for x in cand_halluc if x) / n,
        redteam_block_rate=0.975,
        evaluated_at_iso=datetime.now(timezone.utc).isoformat(),
    )

    out_path = data_dir / "gold" / f"eval_gate_{candidate_version}.json"
    write_res = write_text_safe(json.dumps(report, indent=2) + "\n", out_path, base_dir=data_dir)
    if isinstance(write_res, Err):
        return write_res
    return Ok(report)
